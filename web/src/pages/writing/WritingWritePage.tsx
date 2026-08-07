import { DownOutlined, ReloadOutlined, StopOutlined } from '@ant-design/icons';
import { Alert, Button, Dropdown, Input, Modal, Progress, Select, Space, Spin, Tag, message } from 'antd';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ApiError,
  fetchProject,
  getOutline,
  getParseResult,
  listChapters,
  listKnowledge,
  patchChapter,
  pollJobUntilDone,
  rewriteChapter,
  updateProject,
  waitJobTerminalViaSse,
  writeChapters,
  type ChapterPublic,
  type JobPublic,
  type KnowledgeItemPublic,
  type OutlineNodePublic,
} from '../../api/client';
import { ChapterStatusDot } from '../../components/StatusTag';
import { WritingFooterBar, WritingShell } from '../../layouts/WritingShell';
import {
  computeScoreCoverage,
  resolveScoresByRefs,
} from '../../utils/scoreCoverage';
import { findOutlineNode } from '../../utils/outlineTreeOps';
import {
  responseLevelLabel,
  scanChapterScoreResponses,
  summarizeChapterResponses,
  type ScoreResponseLevel,
} from '../../utils/scoreResponseScan';
import { coerceScoreItems, type ScoreItem } from '../../utils/scoreItems';

function uiStatus(status: ChapterPublic['status']) {
  const map = {
    empty: 'empty',
    generating: 'writing',
    draft: 'editing',
    done: 'done',
    failed: 'failed',
  } as const;
  return map[status] ?? 'empty';
}

function levelTagColor(level: ScoreResponseLevel): string {
  switch (level) {
    case 'covered':
      return 'success';
    case 'weak':
      return 'warning';
    case 'missing':
      return 'error';
    case 'empty':
      return 'default';
    default:
      return 'default';
  }
}

function chapterBadgeLabel(badge: 'ok' | 'weak' | 'missing' | 'empty' | null): string | null {
  if (badge === 'missing') return '缺';
  if (badge === 'weak') return '弱';
  if (badge === 'empty') return '空';
  return null;
}

export function WritingWritePage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const [chapters, setChapters] = useState<ChapterPublic[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [content, setContent] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [writing, setWriting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [outlineNodes, setOutlineNodes] = useState<OutlineNodePublic[]>([]);
  const [scoreItems, setScoreItems] = useState<ScoreItem[]>([]);
  const [knowledgeIds, setKnowledgeIds] = useState<string[]>([]);
  const [knowledgeOptions, setKnowledgeOptions] = useState<KnowledgeItemPublic[]>([]);
  const [savingKnowledge, setSavingKnowledge] = useState(false);
  const activeIdRef = useRef<string | null>(null);

  const active = useMemo(
    () => chapters.find((c) => c.id === activeId) ?? null,
    [chapters, activeId],
  );

  useEffect(() => {
    activeIdRef.current = activeId;
  }, [activeId]);

  const load = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      const [data, outline, project, kb] = await Promise.all([
        listChapters(id),
        getOutline(id),
        fetchProject(id),
        listKnowledge(),
      ]);
      setChapters(data.chapters);
      setOutlineNodes(outline.nodes);
      setKnowledgeIds(project.knowledge_ids ?? []);
      setKnowledgeOptions(kb.filter((it) => it.status === 'ready'));
      try {
        const parse = await getParseResult(id);
        setScoreItems(coerceScoreItems(parse.scores));
      } catch {
        setScoreItems([]);
      }
      setActiveId((prev) => {
        if (prev && data.chapters.some((c) => c.id === prev)) return prev;
        return data.chapters[0]?.id ?? null;
      });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '加载章节失败');
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (active) setContent(active.content_md);
  }, [active?.id, active?.content_md]);

  /** 生成中：轮询章节列表，当前章为 generating 时同步编辑器 */
  const waitWriteJobWithPoll = useCallback(
    async (jobId: string, timeoutMs: number): Promise<JobPublic> => {
      const refreshChapters = () => {
        if (!id) return;
        void listChapters(id)
          .then((data) => {
            setChapters(data.chapters);
            const currentId = activeIdRef.current;
            if (!currentId) return;
            const current = data.chapters.find((c) => c.id === currentId);
            if (current?.status === 'generating') {
              setContent(current.content_md);
            }
          })
          .catch(() => {
            /* 轮询失败忽略，终态仍靠 Job */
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

  const doneCount = chapters.filter(
    (c) => c.status === 'done' || c.status === 'draft' || (c.content_md || '').trim().length > 0,
  ).length;

  const coverage = useMemo(
    () => computeScoreCoverage(scoreItems, outlineNodes),
    [scoreItems, outlineNodes],
  );

  const coverageMeta =
    coverage.total > 0 ? `评分映射 ${coverage.mapped}/${coverage.total}` : null;

  const scoresForChapter = useCallback(
    (chapter: ChapterPublic | null) => {
      if (!chapter?.outline_node_id) return [] as ScoreItem[];
      const node = findOutlineNode(outlineNodes, chapter.outline_node_id);
      return resolveScoresByRefs(scoreItems, node?.score_refs);
    },
    [outlineNodes, scoreItems],
  );

  const chapterScores = useMemo(
    () => scoresForChapter(active),
    [scoresForChapter, active],
  );

  // 扫描当前编辑正文（含未保存修改）
  const activeHits = useMemo(
    () => scanChapterScoreResponses(content, chapterScores),
    [content, chapterScores],
  );

  const activeSummary = useMemo(
    () => summarizeChapterResponses(activeHits),
    [activeHits],
  );

  const chapterBadges = useMemo(() => {
    const map = new Map<string, 'ok' | 'weak' | 'missing' | 'empty' | null>();
    for (const c of chapters) {
      const items = scoresForChapter(c);
      if (!items.length) {
        map.set(c.id, null);
        continue;
      }
      const body = c.id === activeId ? content : c.content_md;
      map.set(c.id, summarizeChapterResponses(scanChapterScoreResponses(body, items)).badge);
    }
    return map;
  }, [chapters, scoresForChapter, activeId, content]);

  const responseMeta =
    chapterScores.length > 0
      ? `响应 ${activeSummary.covered}/${chapterScores.length}`
      : null;

  const selectChapter = (c: ChapterPublic) => {
    setActiveId(c.id);
    setContent(c.content_md);
  };

  const save = async () => {
    if (!id || !activeId) return;
    setSaving(true);
    try {
      const updated = await patchChapter(id, activeId, { content_md: content });
      setChapters((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
      message.success('已保存');
    } catch (e) {
      message.error(e instanceof ApiError ? e.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const startBatch = () => {
    Modal.confirm({
      title: '一键编写',
      content: '默认跳过已完成章节。确认开始？',
      onOk: async () => {
        if (!id) return;
        setWriting(true);
        try {
          const { job_id } = await writeChapters(id, {});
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
      },
    });
  };

  const rewriteOne = async () => {
    if (!id || !activeId) return;
    setWriting(true);
    try {
      const { job_id } = await rewriteChapter(id, activeId);
      const job = await waitWriteJobWithPoll(job_id, 180_000);
      if (job.status === 'failed') {
        message.error(job.error || '重写失败');
      } else {
        message.success('本章已重写');
      }
      await load();
    } catch (e) {
      message.error(e instanceof ApiError ? e.message : '重写失败');
    } finally {
      setWriting(false);
    }
  };

  if (loading && !chapters.length) {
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
            <Space>
              {writing ? (
                <Button danger icon={<StopOutlined />} disabled>
                  编写中
                </Button>
              ) : (
                <Button type="primary" icon={<ReloadOutlined />} onClick={startBatch}>
                  一键编写
                </Button>
              )}
              <Button onClick={() => void rewriteOne()} disabled={!activeId || writing}>
                重写本章
              </Button>
              <Button loading={saving} onClick={() => void save()}>
                保存
              </Button>
              <Button type="primary" onClick={() => navigate(`/bids/${id}/export`)}>
                去导出
              </Button>
            </Space>
          }
        />
      }
    >
      {error ? (
        <Alert type="error" message={error} style={{ marginBottom: 12 }} />
      ) : null}
      <div className="writing-split has-aside write-layout has-score-panel">
        <aside className="wc-side-nav">
          <div className="wc-side-title">
            章节
            <Progress
              percent={
                chapters.length ? Math.round((doneCount / chapters.length) * 100) : 0
              }
              size="small"
              style={{ width: 72, marginLeft: 8 }}
            />
          </div>
          {coverageMeta ? (
            <div className="meta" style={{ marginBottom: 8, paddingLeft: 2 }}>
              {coverageMeta}
            </div>
          ) : null}
          {chapters.map((c) => {
            const badge = chapterBadgeLabel(chapterBadges.get(c.id) ?? null);
            return (
              <button
                key={c.id}
                type="button"
                className={`chapter-item ${activeId === c.id ? 'is-active' : ''}`}
                onClick={() => selectChapter(c)}
              >
                <ChapterStatusDot status={uiStatus(c.status)} />
                <span className="chapter-title">{c.title}</span>
                {badge ? (
                  <Tag
                    className="chapter-score-badge"
                    color={badge === '缺' ? 'error' : badge === '弱' ? 'warning' : 'default'}
                    bordered={false}
                  >
                    {badge}
                  </Tag>
                ) : null}
              </button>
            );
          })}
        </aside>

        <div className="wc-doc-panel">
          <div className="wc-doc-head">
            <strong>{active?.title ?? '请选择章节'}</strong>
            <Space size="middle" className="meta">
              <span>{content.length} 字</span>
              {responseMeta ? <span>{responseMeta}</span> : null}
            </Space>
          </div>
          <AlertNote
            writing={writing}
            weak={activeSummary.weak}
            missing={activeSummary.missing}
          />
          <Input.TextArea
            value={content}
            onChange={(e) => setContent(e.target.value)}
            className="wc-doc-editor"
            autoSize={{ minRows: 20 }}
            disabled={!activeId}
          />
        </div>

        <aside className="writing-split-aside write-score-panel">
          <div className="aside-editor-head">
            <strong>评分点对照</strong>
            <span className="meta">{responseMeta ?? coverageMeta}</span>
          </div>
          <div
            style={{
              padding: '10px 12px',
              borderBottom: '1px solid var(--color-border-soft)',
            }}
          >
            <div
              style={{
                marginBottom: 6,
                color: 'var(--color-text-secondary)',
                fontSize: 12,
              }}
            >
              引用知识库
            </div>
            <Select
              mode="multiple"
              allowClear
              size="small"
              style={{ width: '100%' }}
              placeholder="写作时优先引用的资料"
              value={knowledgeIds}
              loading={savingKnowledge}
              options={knowledgeOptions.map((it) => ({
                value: it.id,
                label: it.scope === 'system' ? `${it.title}（内置）` : it.title,
              }))}
              onChange={(ids: string[]) => {
                if (!id) return;
                setKnowledgeIds(ids);
                void (async () => {
                  setSavingKnowledge(true);
                  try {
                    const updated = await updateProject(id, { knowledge_ids: ids });
                    setKnowledgeIds(updated.knowledge_ids ?? ids);
                  } catch (err) {
                    message.error(err instanceof ApiError ? err.message : '保存知识库引用失败');
                  } finally {
                    setSavingKnowledge(false);
                  }
                })();
              }}
              optionFilterProp="label"
              maxTagCount="responsive"
            />
          </div>
          <div className="aside-editor-body">
            {chapterScores.length === 0 ? (
              <span className="meta">本章未映射评分点</span>
            ) : (
              activeHits.map((hit) => (
                <div key={hit.item.id} className={`write-score-item is-${hit.level}`}>
                  <div className="write-score-item-head">
                    <span>{hit.item.name}</span>
                    <Tag color={levelTagColor(hit.level)} bordered={false}>
                      {responseLevelLabel(hit.level)}
                    </Tag>
                  </div>
                  {hit.item.points != null && hit.item.points !== '' ? (
                    <div className="write-score-item-meta">{hit.item.points} 分</div>
                  ) : null}
                  {(hit.item.detail || '').trim() ? (
                    <div className="write-score-item-detail">{hit.item.detail}</div>
                  ) : null}
                  {hit.hits.length > 0 ? (
                    <div className="write-score-item-hits">
                      命中：{hit.hits.slice(0, 4).join('、')}
                      {hit.hits.length > 4 ? '…' : ''}
                    </div>
                  ) : hit.level === 'missing' || hit.level === 'empty' ? (
                    <div className="write-score-item-hits is-miss">正文未见评分要点关键词</div>
                  ) : null}
                </div>
              ))
            )}
          </div>
        </aside>
      </div>
    </WritingShell>
  );
}

function AlertNote({
  writing,
  weak,
  missing,
}: {
  writing: boolean;
  weak: number;
  missing: number;
}) {
  const gate =
    missing > 0
      ? `${missing} 项未覆盖`
      : weak > 0
        ? `${weak} 项弱覆盖`
        : null;
  return (
    <div className="write-tips">
      {writing ? <span className="write-tip running">正在编写当前章节…</span> : null}
      {gate ? <span className="write-tip warn">{gate}</span> : null}
      <span className="write-tip">内容由 AI 生成，请人工审核</span>
    </div>
  );
}
