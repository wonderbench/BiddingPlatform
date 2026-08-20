import type { MessageInstance } from 'antd/es/message/interface';
import {
  ApiError,
  flattenOutlineNodes,
  putOutlineNodeKnowledgePolicy,
  rewriteChapter,
  saveOutline,
  type ChapterPublic,
  type JobPublic,
  type OutlineNodePublic,
} from '../../../api/client';
import {
  applyBranchSettingsToLeaves,
  collectDescendantLeafIds,
  mergeWriteMetaOntoTree,
  saveWriteMetaMap,
  updateNodeInTree,
  type NodeWriteMeta,
} from './writeMeta';
import type { WriteParagraphSettingsSave } from './WriteParagraphSettingsModal';

function isChapterDone(c: ChapterPublic | undefined): boolean {
  if (!c) return false;
  if (c.status === 'done' || c.status === 'draft') return true;
  return Boolean((c.content_md || '').replace(/\s/g, '').length);
}

type Deps = {
  projectId: string;
  tree: OutlineNodePublic[];
  outlineRevision: number;
  writeMeta: Map<string, NodeWriteMeta>;
  chapterByNode: Map<string, ChapterPublic>;
  settingsMode: 'edit' | 'rewrite';
  findOutlineNode: (tree: OutlineNodePublic[], id: string) => OutlineNodePublic | null;
  setTree: (t: OutlineNodePublic[]) => void;
  setOutlineRevision: (revision: number) => void;
  setWriteMeta: (m: Map<string, NodeWriteMeta>) => void;
  waitWriteJob: (jobId: string, timeoutMs: number) => Promise<JobPublic>;
  runWriteJob: (opts?: { nodeIds?: string[]; force?: boolean }) => Promise<void>;
  load: () => Promise<void>;
  isAbortError: (e: unknown) => boolean;
  setWriting: (v: boolean) => void;
  /** 由页面 App.useApp() 注入，避免静态 message 丢失主题上下文 */
  message: MessageInstance;
};

/** 落库 write_meta；rewrite 模式下再触发 write/rewrite Job */
export async function saveWriteSettingsAndMaybeRewrite(
  payload: WriteParagraphSettingsSave,
  deps: Deps,
): Promise<void> {
  const {
    projectId,
    tree,
    outlineRevision,
    writeMeta,
    chapterByNode,
    settingsMode,
    findOutlineNode,
    setTree,
    setOutlineRevision,
    setWriteMeta,
    waitWriteJob,
    runWriteJob,
    load,
    isAbortError,
    setWriting,
    message,
  } = deps;

  let nextTree: OutlineNodePublic[];
  const nextMeta = new Map(writeMeta);

  if (payload.isLeaf) {
    nextTree = updateNodeInTree(tree, payload.nodeId, {
      title: payload.title,
      target_words: payload.targetWords,
    });
    nextMeta.set(payload.nodeId, payload.meta);
  } else {
    const branch = findOutlineNode(tree, payload.nodeId);
    nextTree = applyBranchSettingsToLeaves(
      tree,
      payload.nodeId,
      payload.title,
      payload.targetWords,
    );
    if (branch) {
      for (const leafId of collectDescendantLeafIds(branch)) {
        const prev = nextMeta.get(leafId);
        nextMeta.set(leafId, {
          ...payload.meta,
          direction: prev?.direction ?? '',
        });
      }
    }
  }

  const treeWithMeta = mergeWriteMetaOntoTree(nextTree, nextMeta);
  const savedOutline = await saveOutline(projectId, {
    nodes: flattenOutlineNodes(treeWithMeta),
    expected_revision: outlineRevision,
  });
  // 知识策略走专用端点；整树 saveOutline 会忽略 write_meta.knowledge_ids
  const targetNodeIds = payload.isLeaf
    ? [payload.nodeId]
    : (() => {
        const branch = findOutlineNode(treeWithMeta, payload.nodeId);
        return branch ? collectDescendantLeafIds(branch) : [payload.nodeId];
      })();
  for (const nid of targetNodeIds) {
    await putOutlineNodeKnowledgePolicy(projectId, nid, {
      mode: payload.knowledgeMode,
      knowledge_ids: payload.knowledgeIds,
    });
  }
  setTree(treeWithMeta);
  setOutlineRevision(savedOutline.revision ?? outlineRevision);
  setWriteMeta(nextMeta);
  saveWriteMetaMap(projectId, nextMeta);
  message.success(settingsMode === 'rewrite' ? '设置已保存，开始生成' : '设置已保存');

  if (settingsMode !== 'rewrite' || !payload.isLeaf) return;

  const chapter = chapterByNode.get(payload.nodeId);
  if (chapter && isChapterDone(chapter)) {
    setWriting(true);
    try {
      const { job_id } = await rewriteChapter(projectId, chapter.id);
      const job = await waitWriteJob(job_id, 180_000);
      if (job.status === 'failed') {
        message.error(job.error || '重写失败');
      } else {
        message.success('本段已重写');
      }
      await load();
    } catch (e) {
      if (isAbortError(e)) return;
      message.error(e instanceof ApiError ? e.message : '重写失败');
    } finally {
      setWriting(false);
    }
    return;
  }

  await runWriteJob({
    nodeIds: [payload.nodeId],
    force: Boolean(chapter?.content_md?.trim()),
  });
}
