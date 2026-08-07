import { DownOutlined, ReloadOutlined, StopOutlined } from '@ant-design/icons';
import { Alert, Button, Dropdown, Input, Modal, Progress, Space, Spin, message } from 'antd';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ApiError,
  getOutline,
  getParseResult,
  listChapters,
  patchChapter,
  pollJobUntilDone,
  rewriteChapter,
  writeChapters,
  type ChapterPublic,
  type OutlineNodePublic,
} from '../../api/client';
import { ChapterStatusDot } from '../../components/StatusTag';
import { WritingFooterBar, WritingShell } from '../../layouts/WritingShell';
import {
  computeScoreCoverage,
  findOutlineNode,
  resolveScoresByRefs,
} from '../../utils/scoreCoverage';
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

  const active = useMemo(
    () => chapters.find((c) => c.id === activeId) ?? null,
    [chapters, activeId],
  );

  const load = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      const [data, outline] = await Promise.all([listChapters(id), getOutline(id)]);
      setChapters(data.chapters);
      setOutlineNodes(outline.nodes);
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

  const doneCount = chapters.filter(
    (c) => c.status === 'done' || c.status === 'draft' || (c.content_md || '').trim().length > 0,
  ).length;

  const coverage = useMemo(
    () => computeScoreCoverage(scoreItems, outlineNodes),
    [scoreItems, outlineNodes],
  );

  const coverageMeta =
    coverage.total > 0 ? `评分映射 ${coverage.mapped}/${coverage.total}` : null;

  const chapterScores = useMemo(() => {
    if (!active?.outline_node_id) return [];
    const node = findOutlineNode(outlineNodes, active.outline_node_id);
    return resolveScoresByRefs(scoreItems, node?.score_refs);
  }, [active?.outline_node_id, outlineNodes, scoreItems]);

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
          const job = await pollJobUntilDone(job_id, { intervalMs: 800, timeoutMs: 300_000 });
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
      const job = await pollJobUntilDone(job_id, { intervalMs: 800, timeoutMs: 180_000 });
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
          {chapters.map((c) => (
            <button
              key={c.id}
              type="button"
              className={`chapter-item ${activeId === c.id ? 'is-active' : ''}`}
              onClick={() => selectChapter(c)}
            >
              <ChapterStatusDot status={uiStatus(c.status)} />
              <span className="chapter-title">{c.title}</span>
            </button>
          ))}
        </aside>

        <div className="wc-doc-panel">
          <div className="wc-doc-head">
            <strong>{active?.title ?? '请选择章节'}</strong>
            <span className="meta">{content.length} 字</span>
          </div>
          <AlertNote writing={writing} />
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
            {coverageMeta ? <span className="meta">{coverageMeta}</span> : null}
          </div>
          <div className="aside-editor-body">
            {chapterScores.length === 0 ? (
              <span className="meta">本章未映射评分点</span>
            ) : (
              chapterScores.map((it) => (
                <div key={it.id} className="write-score-item">
                  <div className="write-score-item-head">{it.name}</div>
                  {it.points != null && it.points !== '' ? (
                    <div className="write-score-item-meta">{it.points} 分</div>
                  ) : null}
                  {(it.detail || '').trim() ? (
                    <div className="write-score-item-detail">{it.detail}</div>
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

function AlertNote({ writing }: { writing: boolean }) {
  return (
    <div className="write-tips">
      {writing ? <span className="write-tip running">正在编写当前章节…</span> : null}
      <span className="write-tip">内容由 AI 生成，请人工审核</span>
    </div>
  );
}
