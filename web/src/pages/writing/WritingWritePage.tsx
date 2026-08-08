import {
  CopyOutlined,
  DeleteOutlined,
  DownOutlined,
  ThunderboltOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons';
import { Alert, Button, Dropdown, Modal, Spin, message } from 'antd';
import type { Key } from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ApiError,
  fetchProject,
  flattenOutlineNodes,
  getOutline,
  getParseResult,
  listChapters,
  listKnowledge,
  pollJobUntilDone,
  rewriteChapter,
  waitJobTerminalViaSse,
  writeChapters,
  type ChapterPublic,
  type JobPublic,
  type KnowledgeItemPublic,
  type OutlineNodePublic,
} from '../../api/client';
import { PAGE_WORDS } from '../../components/LengthPresetModal';
import { WritingFooterBar, WritingShell } from '../../layouts/WritingShell';
import {
  collectLeafIds,
  collectLeafNodes,
  countContentChars,
  countLeaves,
  findOutlineNode,
  formatOutlineText,
} from '../../utils/outlineTreeOps';
import {
  resolveScoresByRefs,
} from '../../utils/scoreCoverage';
import { coerceScoreItems, type ScoreItem } from '../../utils/scoreItems';
import { WriteBodyTree } from './write/WriteBodyTree';
import { WriteChapterDrawer } from './write/WriteChapterDrawer';
import styles from './write/WritePage.module.css';
import { WriteStatsBar } from './write/WriteStatsBar';

function isChapterDone(c: ChapterPublic | undefined): boolean {
  if (!c) return false;
  if (c.status === 'done' || c.status === 'draft') return true;
  return countContentChars(c.content_md) > 0;
}

export function WritingWritePage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const [projectTitle, setProjectTitle] = useState('');
  const [tree, setTree] = useState<OutlineNodePublic[]>([]);
  const [chapters, setChapters] = useState<ChapterPublic[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [writing, setWriting] = useState(false);
  const [expandedKeys, setExpandedKeys] = useState<Key[]>([]);
  const [scoreItems, setScoreItems] = useState<ScoreItem[]>([]);
  const [knowledgeIds, setKnowledgeIds] = useState<string[]>([]);
  const [knowledgeOptions, setKnowledgeOptions] = useState<KnowledgeItemPublic[]>([]);
  const [drawerNodeId, setDrawerNodeId] = useState<string | null>(null);
  const activeIdRef = useRef<string | null>(null);

  useEffect(() => {
    activeIdRef.current = drawerNodeId;
  }, [drawerNodeId]);

  const chapterByNode = useMemo(() => {
    const m = new Map<string, ChapterPublic>();
    for (const c of chapters) m.set(c.outline_node_id, c);
    return m;
  }, [chapters]);

  const load = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      const [outline, data, project, kb] = await Promise.all([
        getOutline(id),
        listChapters(id),
        fetchProject(id),
        listKnowledge(),
      ]);
      setTree(outline.nodes);
      setChapters(data.chapters);
      setProjectTitle(project.title || '方案正文');
      setKnowledgeIds(project.knowledge_ids ?? []);
      setKnowledgeOptions(kb.filter((it) => it.status === 'ready'));
      setExpandedKeys(flattenOutlineNodes(outline.nodes).map((n) => n.id));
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

  useEffect(() => {
    void load();
  }, [load]);

  const waitWriteJobWithPoll = useCallback(
    async (jobId: string, timeoutMs: number): Promise<JobPublic> => {
      const refreshChapters = () => {
        if (!id) return;
        void listChapters(id)
          .then((data) => setChapters(data.chapters))
          .catch(() => {
            /* 轮询失败忽略 */
          });
      };
      const timer = window.setInterval(refreshChapters, 400);
      try {
        try {
          const viaSse = await waitJobTerminalViaSse(jobId, {
            timeoutMs,
            onUpdate: () => refreshChapters(),
          });
          if (viaSse.status === 'succeeded' || viaSse.status === 'failed') {
            return viaSse;
          }
        } catch {
          /* SSE 不可用时回退轮询 */
        }
        return await pollJobUntilDone(jobId, {
          intervalMs: 400,
          timeoutMs,
          onUpdate: () => refreshChapters(),
        });
      } finally {
        window.clearInterval(timer);
      }
    },
    [id],
  );

  const leaves = useMemo(() => collectLeafNodes(tree), [tree]);

  const stats = useMemo(() => {
    const leafCount = countLeaves(tree);
    let targetWords = 0;
    let generatedWords = 0;
    let doneLeafCount = 0;
    for (const leaf of leaves) {
      targetWords += leaf.target_words || 0;
      const ch = chapterByNode.get(leaf.id);
      generatedWords += countContentChars(ch?.content_md);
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

  const drawerChapter = drawerNodeId ? chapterByNode.get(drawerNodeId) ?? null : null;
  const drawerScores = useMemo(() => {
    if (!drawerNodeId) return [] as ScoreItem[];
    const node = findOutlineNode(tree, drawerNodeId);
    return resolveScoresByRefs(scoreItems, node?.score_refs);
  }, [drawerNodeId, tree, scoreItems]);

  const runWriteJob = async (nodeIds?: string[]) => {
    if (!id) return;
    setWriting(true);
    try {
      const { job_id } = await writeChapters(id, nodeIds ? { node_ids: nodeIds } : {});
      const job = await waitWriteJobWithPoll(job_id, 300_000);
      if (job.status === 'failed') {
        message.error(job.error || '编写失败');
      } else {
        message.success('编写完成');
      }
      await load();
    } catch (e) {
      message.error(e instanceof ApiError ? e.message : '编写失败');
    } finally {
      setWriting(false);
    }
  };

  const startBatchAll = () => {
    Modal.confirm({
      title: '批量生成',
      content: '将为未完成的正文节点生成内容，已有正文默认跳过。确认开始？',
      onOk: () => runWriteJob(),
    });
  };

  const startBatchBranch = (nodeId: string) => {
    const node = findOutlineNode(tree, nodeId);
    if (!node) return;
    const leafIds = collectLeafIds(node);
    Modal.confirm({
      title: '批量生成本枝',
      content: `将生成「${node.title}」下 ${leafIds.length} 个正文节点（已有正文默认跳过）。`,
      onOk: () => runWriteJob(leafIds),
    });
  };

  const generateLeaf = async (nodeId: string) => {
    if (!id) return;
    const chapter = chapterByNode.get(nodeId);
    if (chapter && isChapterDone(chapter)) {
      setWriting(true);
      try {
        const { job_id } = await rewriteChapter(id, chapter.id);
        const job = await waitWriteJobWithPoll(job_id, 180_000);
        if (job.status === 'failed') {
          message.error(job.error || '重写失败');
        } else {
          message.success('本段已重写');
        }
        await load();
      } catch (e) {
        message.error(e instanceof ApiError ? e.message : '生成本段失败');
      } finally {
        setWriting(false);
      }
      return;
    }
    await runWriteJob([nodeId]);
  };

  const rewriteDrawer = async () => {
    if (!id || !drawerChapter) return;
    setWriting(true);
    try {
      const { job_id } = await rewriteChapter(id, drawerChapter.id);
      const job = await waitWriteJobWithPoll(job_id, 180_000);
      if (job.status === 'failed') {
        message.error(job.error || '重写失败');
      } else {
        message.success('本段已重写');
      }
      await load();
    } catch (e) {
      message.error(e instanceof ApiError ? e.message : '重写失败');
    } finally {
      setWriting(false);
    }
  };

  const onCopyOutline = async () => {
    const text = formatOutlineText(tree);
    if (!text) {
      message.warning('暂无目录可复制');
      return;
    }
    try {
      await navigator.clipboard.writeText(text);
      message.success('目录已复制');
    } catch {
      message.error('复制失败');
    }
  };

  if (loading && !tree.length && !chapters.length) {
    return (
      <WritingShell step="write" bidId={id} reached="write">
        <div style={{ padding: 48, textAlign: 'center' }}>
          <Spin />
        </div>
      </WritingShell>
    );
  }

  return (
    <WritingShell
      step="write"
      bidId={id}
      reached="write"
      footer={
        <WritingFooterBar
          left={
            <Dropdown
              menu={{
                items: [
                  {
                    key: 'outline',
                    label: '生成方案目录',
                    onClick: () => navigate(`/bids/${id}/outline`),
                  },
                ],
              }}
            >
              <Button icon={<DownOutlined />}>回退</Button>
            </Dropdown>
          }
          center={
            <Button
              type="primary"
              size="large"
              icon={<ThunderboltOutlined />}
              loading={writing}
              disabled={leaves.length === 0}
              onClick={startBatchAll}
            >
              批量生成
            </Button>
          }
          right={
            <Button type="primary" onClick={() => navigate(`/bids/${id}/export`)}>
              去导出
            </Button>
          }
        />
      }
    >
      {error ? <Alert type="error" message={error} style={{ marginBottom: 12 }} /> : null}
      <div className={styles.writeLayout}>
        <div className={styles.writeHead}>
          <div className={styles.writeHeadLeft}>
            <h1 className={styles.writeTitle}>{projectTitle || '方案正文'}</h1>
            <div className={styles.toolbar}>
              <Dropdown
                menu={{
                  items: [
                    {
                      key: 'expand',
                      label: '全部展开',
                      onClick: () =>
                        setExpandedKeys(flattenOutlineNodes(tree).map((n) => n.id)),
                    },
                    {
                      key: 'collapse',
                      label: '全部收起',
                      onClick: () => setExpandedKeys([]),
                    },
                  ],
                }}
              >
                <Button size="small" icon={<UnorderedListOutlined />}>
                  层级操作
                </Button>
              </Dropdown>
              <Button size="small" icon={<CopyOutlined />} onClick={() => void onCopyOutline()}>
                复制目录
              </Button>
              <Button
                size="small"
                icon={<DeleteOutlined />}
                onClick={() =>
                  Modal.confirm({
                    title: '删除目录？',
                    content: '正文步不直接删除目录。请回「生成方案目录」管理树结构。',
                    okText: '去目录',
                    onOk: () => navigate(`/bids/${id}/outline`),
                  })
                }
              >
                删除目录
              </Button>
            </div>
          </div>
          <WriteStatsBar stats={stats} />
        </div>

        <div className={styles.treePanel}>
          <div className={styles.treeWrap}>
            <WriteBodyTree
              tree={tree}
              chapterByNode={chapterByNode}
              expandedKeys={expandedKeys}
              onExpand={(keys) => setExpandedKeys(keys as Key[])}
              handlers={{
                onOpenLeaf: (nodeId) => setDrawerNodeId(nodeId),
                onGenerateLeaf: (nodeId) => void generateLeaf(nodeId),
                onBatchBranch: startBatchBranch,
                writing,
              }}
            />
          </div>
        </div>
      </div>

      <WriteChapterDrawer
        open={Boolean(drawerNodeId)}
        projectId={id}
        chapter={drawerChapter}
        scoreItems={drawerScores}
        knowledgeIds={knowledgeIds}
        knowledgeOptions={knowledgeOptions}
        writing={writing}
        onClose={() => setDrawerNodeId(null)}
        onSaved={(updated) => {
          setChapters((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
        }}
        onRewrite={() => void rewriteDrawer()}
        onKnowledgeChange={setKnowledgeIds}
      />
    </WritingShell>
  );
}
