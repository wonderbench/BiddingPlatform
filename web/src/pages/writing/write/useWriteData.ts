import type { Key } from 'react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ApiError,
  fetchProject,
  flattenOutlineNodes,
  getOutline,
  getParseResult,
  listChapters,
  listKnowledge,
  type ChapterPublic,
  type KnowledgeItemPublic,
  type OutlineNodePublic,
} from '../../../api/client';
import { PAGE_WORDS } from '../../../components/LengthPresetModal';
import { collectLeafNodes, countLeaves } from '../../../utils/outlineTreeOps';
import { coerceScoreItems, type ScoreItem } from '../../../utils/scoreItems';
import { chapterCharCount, isChapterDone } from './chapterProgress';
import { loadWriteMetaMap, seedWriteMetaFromTree, type NodeWriteMeta } from './writeMeta';

/**
 * 正文页服务端数据：目录树（含 revision）、章节、项目知识库、评分项，以及由其派生的进度统计。
 * load() 是写作/保存后的统一刷新入口。
 */
export function useWriteData(id: string) {
  const [projectTitle, setProjectTitle] = useState('');
  const [tree, setTree] = useState<OutlineNodePublic[]>([]);
  const [outlineRevision, setOutlineRevision] = useState(1);
  const [chapters, setChapters] = useState<ChapterPublic[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedKeys, setExpandedKeys] = useState<Key[]>([]);
  const [scoreItems, setScoreItems] = useState<ScoreItem[]>([]);
  const [knowledgeIds, setKnowledgeIds] = useState<string[]>([]);
  const [knowledgeOptions, setKnowledgeOptions] = useState<KnowledgeItemPublic[]>([]);
  const [writeMeta, setWriteMeta] = useState<Map<string, NodeWriteMeta>>(() => new Map());
  /** 已安排补拉正文的章节，避免 summary 轮询重复打全文接口 */
  const [bodyHydratePending] = useState(() => new Set<string>());

  const chapterByNode = useMemo(() => {
    const m = new Map<string, ChapterPublic>();
    for (const c of chapters) m.set(c.outline_node_id, c);
    return m;
  }, [chapters]);

  // 拉取并写入全部服务端数据；loading/error 的起始状态由调用方负责置位
  const fetchAll = useCallback(async () => {
    if (!id) return;
    try {
      const [outline, data, project, kb] = await Promise.all([
        getOutline(id),
        listChapters(id),
        fetchProject(id),
        listKnowledge(),
      ]);
      setTree(outline.nodes);
      setOutlineRevision(outline.revision ?? 1);
      setChapters(data.chapters);
      setProjectTitle(project.title || '方案正文');
      setKnowledgeIds(project.knowledge_ids ?? []);
      setKnowledgeOptions(kb.filter((it) => it.status === 'ready'));
      setExpandedKeys(flattenOutlineNodes(outline.nodes).map((n) => n.id));
      // 库字段优先；sessionStorage 仅补缺
      setWriteMeta(seedWriteMetaFromTree(outline.nodes, loadWriteMetaMap(id)));
      try {
        const parse = await getParseResult(id);
        setScoreItems(coerceScoreItems(parse.scores));
      } catch {
        setScoreItems([]);
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '加载正文失败');
    } finally {
      setLoading(false);
    }
  }, [id]);

  // 写作/保存后的统一刷新入口
  const load = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    setError(null);
    await fetchAll();
  }, [id, fetchAll]);

  // 换项目时在渲染期回到加载态（初次挂载的初值已是加载态）
  const [loadedId, setLoadedId] = useState(id);
  if (loadedId !== id) {
    setLoadedId(id);
    setLoading(true);
    setError(null);
  }

  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect -- fetchAll 仅在 await 之后写状态（标准数据拉取），规则无法识别异步边界
    void fetchAll();
  }, [fetchAll]);

  const leaves = useMemo(() => collectLeafNodes(tree), [tree]);

  const stats = useMemo(() => {
    const leafCount = countLeaves(tree);
    let targetWords = 0;
    let generatedWords = 0;
    let doneLeafCount = 0;
    for (const leaf of leaves) {
      targetWords += leaf.target_words || 0;
      const ch = chapterByNode.get(leaf.id);
      generatedWords += chapterCharCount(ch);
      if (isChapterDone(ch)) doneLeafCount += 1;
    }
    const progressPct = leafCount ? Math.round((doneLeafCount / leafCount) * 100) : 0;
    return {
      targetWords,
      targetPages: targetWords <= 0 ? 0 : Math.ceil(targetWords / PAGE_WORDS),
      generatedWords,
      generatedPages: generatedWords <= 0 ? 0 : Math.ceil(generatedWords / PAGE_WORDS),
      leafCount,
      doneLeafCount,
      progressPct,
    };
  }, [tree, leaves, chapterByNode]);

  return {
    projectTitle,
    tree,
    setTree,
    outlineRevision,
    setOutlineRevision,
    chapters,
    setChapters,
    loading,
    error,
    expandedKeys,
    setExpandedKeys,
    scoreItems,
    knowledgeIds,
    setKnowledgeIds,
    knowledgeOptions,
    writeMeta,
    setWriteMeta,
    bodyHydratePending,
    chapterByNode,
    load,
    leaves,
    stats,
  };
}

export type WriteData = ReturnType<typeof useWriteData>;
