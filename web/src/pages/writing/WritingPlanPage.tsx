import { DownOutlined, ReloadOutlined, RightOutlined } from '@ant-design/icons';
import { Alert, App, Button, Dropdown, Input, Segmented, Space, Spin, Table } from 'antd';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { useUnsavedGuard } from '../../hooks/useUnsavedGuard';
import {
  ApiError,
  confirmPlan,
  fetchProject,
  generatePlan,
  getPlan,
  getParseResult,
  listAiProviders,
  pollJobUntilDone,
  cancelJob,
  savePlan,
  waitJobTerminalViaSse,
  type BoqItem,
  type PlanPublic,
  type ProviderPublic,
} from '../../api/client';
import { CatalogConfigModal } from '../../components/CatalogConfigModal';
import { ModelSelect } from '../../components/ModelSelect';
import { PlanMarkdownPreview } from '../../components/PlanMarkdownPreview';
import { WritingFooterBar, WritingShell, type WritingStep } from '../../layouts/WritingShell';
import { confirmProjectRollback } from './confirmProjectRollback';
import { JobProgressHint } from './JobProgressHint';
import { clearJob, rememberJob } from './jobSession';
import { resolveReachedWritingStep } from './resolveReachedWritingStep';
import { PlanKnowledgeReadonly } from './plan/PlanKnowledgeReadonly';
import { resolveCatalogChapters } from '../../utils/catalogChapters';
import { extractPlanOutline } from '../../utils/planOutline';
import { coerceScoreItems, type ScoreItem } from '../../utils/scoreItems';

const PLAN_POLL_MS = 250;
const PLAN_PROGRESS_PLACEHOLDERS = new Set([
  '正在生成规划结构…',
  '（正在生成结构化规划章节…）',
]);

/** 失败/未发布草稿时，须有实质正文才可进目录 */
function isSubstantialPlanContent(text: string): boolean {
  const t = text.trim();
  if (t.length <= 50) return false;
  if (PLAN_PROGRESS_PLACEHOLDERS.has(t)) return false;
  for (const p of PLAN_PROGRESS_PLACEHOLDERS) {
    if (t.startsWith(p)) return false;
  }
  return true;
}

type CtxKey = 'score' | 'overview' | 'boq';
type ViewMode = 'preview' | 'edit';

/** 进页加载三态：仅 not_found 允许自动开流，failed 禁止误触发付费生成 */
type PlanLoadResult =
  | { status: 'loaded'; plan: PlanPublic }
  | { status: 'not_found' }
  | { status: 'failed' };

function planDisplayContent(plan: PlanPublic): string {
  const display =
    plan.generating || plan.unpublished_draft
      ? plan.draft_preview || plan.content_md || ''
      : plan.content_md || '';
  return display;
}

async function sha256Hex(text: string): Promise<string> {
  const data = new TextEncoder().encode(text);
  const hash = await crypto.subtle.digest('SHA-256', data);
  return Array.from(new Uint8Array(hash))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

function asStringList(raw: unknown): string[] {
  if (Array.isArray(raw)) {
    return raw.map((x) => String(x).trim()).filter(Boolean);
  }
  if (typeof raw === 'string' && raw.trim()) {
    return raw
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean);
  }
  return [];
}

/** 与后端 resolve_catalog_basis 对齐的轻量前端摘取 */
function catalogLinesFromOverview(ov: Record<string, unknown>, mode: string): string[] {
  if (mode === 'tech_dir') return asStringList(ov.tech_dir);
  if (mode === 'existing') {
    const existing = asStringList(ov.existing_toc);
    if (existing.length) return existing;
    return asStringList(ov.toc);
  }
  if (mode === 'part') {
    return asStringList(ov.part_basis_text).filter((ln) => !ln.startsWith('依据工程量清单'));
  }
  return [];
}

/**
 * Step2 项目规划：左栏只读 Step1 上下文，右栏规划稿（预览/编辑）。
 * 生成：Worker 流式落库 + 前端短轮询；Job 终态用 SSE（失败则轮询），与写章同构。
 */
export function WritingPlanPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const [content, setContent] = useState('');
  /** 服务端已落盘的正文基线：content 与其不同即为未保存修改 */
  const [savedContent, setSavedContent] = useState('');
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  /** 空稿生成中：区分排队与已有字流出 */
  const [streamPhase, setStreamPhase] = useState<'idle' | 'queued' | 'streaming'>('idle');
  const [saving, setSaving] = useState(false);
  const [empty, setEmpty] = useState(true);
  const [truncated, setTruncated] = useState(false);
  const [projectTitle, setProjectTitle] = useState('');
  const [knowledgeIds, setKnowledgeIds] = useState<string[]>([]);
  const [reachedStep, setReachedStep] = useState<WritingStep>('plan');
  const [ctxOpen, setCtxOpen] = useState<CtxKey | null>(null);
  const [overview, setOverview] = useState('');
  const [scoreItems, setScoreItems] = useState<ScoreItem[]>([]);
  const [boqItems, setBoqItems] = useState<BoqItem[]>([]);
  const [boqText, setBoqText] = useState('');
  const [basisMode, setBasisMode] = useState<string | null>(null);
  const [catalogLines, setCatalogLines] = useState<string[]>([]);
  const [catalogOpen, setCatalogOpen] = useState(false);
  const [catalogStyle, setCatalogStyle] = useState('通用');
  const [catalogLevel, setCatalogLevel] = useState(3);
  const [chapterDepths, setChapterDepths] = useState<Record<string, number>>({});
  /** 默认预览：生成中看层级；改稿切编辑 */
  const [viewMode, setViewMode] = useState<ViewMode>('preview');
  /** 规划大纲（从正文标题抽出）默认展开，位于左栏最上 */
  const [outlineOpen, setOutlineOpen] = useState(true);
  /** 流式时预览节流，减轻 Markdown 全量重解析卡顿 */
  const [previewContent, setPreviewContent] = useState('');
  /** 乐观锁：保存时带 expected_revision */
  const [planRevision, setPlanRevision] = useState(1);
  const [modelRef, setModelRef] = useState<string | undefined>();
  const [providers, setProviders] = useState<ProviderPublic[]>([]);
  /** 加载失败态：页面内可重试；期间禁用保存/下一步，避免空稿覆盖服务端正式稿 */
  const [loadFailed, setLoadFailed] = useState(false);
  /** 生成失败原因（持久 Alert） */
  const [failReason, setFailReason] = useState<string | null>(null);
  const [unpublishedDraft, setUnpublishedDraft] = useState(false);
  const [draftContentHash, setDraftContentHash] = useState<string | null>(null);
  const [draftRevision, setDraftRevision] = useState<number | null>(null);
  /** 重试计数：自增即重跑进页加载逻辑（复用生成中恢复等既有分支） */
  const [retryNonce, setRetryNonce] = useState(0);
  const autoStartedRef = useRef(false);
  const generatingRef = useRef(false);
  const activeJobIdRef = useRef<string | null>(null);
  useUnsavedGuard(!loading && !generating && content !== savedContent, {
    message: '规划正文有未保存的修改，离开后将丢失。',
  });

  useEffect(() => {
    if (!generating) {
      setPreviewContent(content);
      return;
    }
    const t = window.setTimeout(() => setPreviewContent(content), 280);
    return () => window.clearTimeout(t);
  }, [content, generating]);

  useEffect(() => {
    void listAiProviders()
      .then(setProviders)
      .catch(() => setProviders([]));
  }, []);

  const applyPlan = (plan: PlanPublic) => {
    const display = planDisplayContent(plan);
    setContent(display);
    setSavedContent(display);
    setEmpty(!display.trim());
    setTruncated(Boolean(plan.truncated));
    setFailReason(plan.fail_reason?.trim() || null);
    setUnpublishedDraft(Boolean(plan.unpublished_draft));
    setDraftContentHash(plan.draft_content_hash?.trim() || null);
    setDraftRevision(
      typeof plan.draft_revision === 'number' && plan.draft_revision >= 1
        ? plan.draft_revision
        : null,
    );
    if (typeof plan.revision === 'number' && plan.revision >= 1) {
      setPlanRevision(plan.revision);
    }
    // 每次以服务端 meta 为准，避免换项目/无配置稿残留旧分章深度
    setCatalogStyle(plan.catalog_style?.trim() || '通用');
    setCatalogLevel(
      typeof plan.catalog_level === 'number' && plan.catalog_level >= 3 && plan.catalog_level <= 7
        ? plan.catalog_level
        : 3,
    );
    setChapterDepths(
      plan.chapter_depths && typeof plan.chapter_depths === 'object'
        ? { ...plan.chapter_depths }
        : {},
    );
  };

  const loadPlan = useCallback(async (): Promise<PlanLoadResult> => {
    if (!id) return { status: 'failed' };
    setLoading(true);
    setLoadFailed(false);
    try {
      let notFound = false;
      const [plan, project] = await Promise.all([
        getPlan(id).catch((err: unknown) => {
          if (err instanceof ApiError && err.status === 404) {
            notFound = true;
            return null;
          }
          throw err;
        }),
        fetchProject(id).catch(() => null),
      ]);
      if (project) {
        setProjectTitle(project.title || '');
        setKnowledgeIds(project.knowledge_ids ?? []);
        setReachedStep(resolveReachedWritingStep(project.current_step));
      }
      if (plan) {
        applyPlan(plan);
      } else {
        setContent('');
        setSavedContent('');
        setEmpty(true);
        setTruncated(false);
        setCatalogStyle('通用');
        setCatalogLevel(3);
        setChapterDepths({});
      }
      try {
        const parse = await getParseResult(id);
        const ov = parse.overview;
        let summary = '';
        let mode: string | null = null;
        let lines: string[] = [];
        if (ov && typeof ov === 'object' && !Array.isArray(ov)) {
          const rec = ov as Record<string, unknown>;
          const s = rec.summary;
          summary = typeof s === 'string' ? s : '';
          mode = typeof rec.basis_mode === 'string' ? rec.basis_mode : null;
          lines = catalogLinesFromOverview(rec, mode || 'score');
        }
        setOverview(summary);
        setBasisMode(mode);
        setCatalogLines(lines);
        setScoreItems(coerceScoreItems(parse.scores));
        setBoqItems(Array.isArray(parse.boq_items) ? (parse.boq_items as BoqItem[]) : []);
        setBoqText(typeof parse.boq === 'string' ? parse.boq : '');
      } catch {
        /* 无解析结果时左栏空态即可 */
        setBasisMode(null);
        setCatalogLines([]);
      }
      if (plan) return { status: 'loaded', plan };
      if (notFound) return { status: 'not_found' };
      setLoadFailed(true);
      return { status: 'failed' };
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '加载失败';
      message.error(msg);
      setLoadFailed(true);
      return { status: 'failed' };
    } finally {
      setLoading(false);
    }
  }, [id, message]);

  /** 生成中轮询正文；与 Job SSE/轮询并行 */
  const pollPlanWhileGenerating = useCallback(
    (signal: { stopped: boolean }) => {
      const tick = async () => {
        if (!id || signal.stopped) return;
        try {
          const preview = await getPlan(id);
          if (signal.stopped) return;
          const text = preview.draft_preview || preview.content_md;
          if (text) {
            setContent(text);
            setEmpty(false);
            setStreamPhase('streaming');
          } else if (preview.generating) {
            setStreamPhase((p) => (p === 'streaming' ? p : 'queued'));
          }
          if (preview.truncated) setTruncated(true);
        } catch {
          /* 404/短暂失败：保持排队态 */
        }
      };
      void tick();
      return window.setInterval(() => void tick(), PLAN_POLL_MS);
    },
    [id],
  );

  const waitJobDone = useCallback(async (jobId: string) => {
    const timeoutMs = 10 * 60 * 1000;
    try {
      const viaSse = await waitJobTerminalViaSse(jobId, { timeoutMs });
      if (viaSse.status === 'succeeded' || viaSse.status === 'failed') {
        return viaSse;
      }
    } catch {
      /* SSE 不可用时回退轮询 */
    }
    return pollJobUntilDone(jobId, { intervalMs: 800, timeoutMs });
  }, []);

  const onGenerate = useCallback(async () => {
    if (!id || generatingRef.current) return;
    generatingRef.current = true;
    setGenerating(true);
    setViewMode('preview');
    setContent('');
    setSavedContent('');
    setEmpty(true);
    setTruncated(false);
    setStreamPhase('queued');
    const signal = { stopped: false };
    const timer = pollPlanWhileGenerating(signal);
    try {
      const { job_id } = await generatePlan(id, modelRef ? { model_ref: modelRef } : undefined);
      activeJobIdRef.current = job_id;
      rememberJob('plan', id, job_id);
      const job = await waitJobDone(job_id);
      signal.stopped = true;
      window.clearInterval(timer);
      if (job.status === 'cancelled') {
        message.info('已取消生成');
        await loadPlan();
        return;
      }
      if (job.status === 'failed') {
        const plan = await getPlan(id).catch(() => null);
        if (plan?.unpublished_draft && planDisplayContent(plan).trim()) {
          applyPlan(plan);
          message.warning(
            plan.fail_reason
              ? `生成未完整发布（${plan.fail_reason}）。已保留草稿，可编辑后保存或重新生成。`
              : '生成未完整发布。已保留草稿，可编辑后保存或重新生成。',
          );
        } else {
          message.error(job.error || plan?.fail_reason || '生成失败，可手动编辑后保存');
          await loadPlan();
        }
        return;
      }
      const plan = await getPlan(id);
      applyPlan(plan);
      if (plan.truncated) {
        message.warning('正文过长，已做安全截断');
      } else {
        message.success('规划已生成');
      }
    } catch (err) {
      signal.stopped = true;
      window.clearInterval(timer);
      const msg = err instanceof ApiError ? err.message : '生成失败';
      message.error(msg);
    } finally {
      signal.stopped = true;
      window.clearInterval(timer);
      activeJobIdRef.current = null;
      clearJob('plan', id);
      generatingRef.current = false;
      setGenerating(false);
      setStreamPhase('idle');
    }
  }, [id, loadPlan, message, modelRef, pollPlanWhileGenerating, waitJobDone]);

  // 加载失败重试：复位一次性守卫，经 retryNonce 重跑进页逻辑（含生成中恢复分支）
  const onRetryLoad = () => {
    autoStartedRef.current = false;
    setRetryNonce((n) => n + 1);
  };

  // 进页：加载；仅明确无规划（404）时自动开流一次；加载失败绝不自动付费
  useEffect(() => {
    if (!id) return;
    setContent('');
    setSavedContent('');
    setEmpty(true);
    autoStartedRef.current = false;
    let cancelled = false;
    void (async () => {
      const result = await loadPlan();
      if (cancelled || autoStartedRef.current) return;
      autoStartedRef.current = true;
      if (result.status === 'loaded' && result.plan.generating) {
        const plan = result.plan;
        setGenerating(true);
        generatingRef.current = true;
        setViewMode('preview');
        setStreamPhase(plan.content_md?.trim() || plan.draft_preview?.trim() ? 'streaming' : 'queued');
        const signal = { stopped: false };
        const timer = pollPlanWhileGenerating(signal);
        const deadline = Date.now() + 10 * 60 * 1000;
        while (!cancelled && Date.now() < deadline) {
          await new Promise((r) => window.setTimeout(r, PLAN_POLL_MS));
          try {
            const cur = await getPlan(id);
            const text = cur.draft_preview || cur.content_md;
            if (text) {
              setContent(text);
              setEmpty(false);
              setStreamPhase('streaming');
            }
            if (!cur.generating) {
              applyPlan(cur);
              break;
            }
          } catch {
            /* continue */
          }
        }
        signal.stopped = true;
        window.clearInterval(timer);
        generatingRef.current = false;
        setGenerating(false);
        setStreamPhase('idle');
        return;
      }
      if (result.status === 'not_found') {
        void onGenerate();
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 进页一次性；retryNonce 驱动手动重试
  }, [id, retryNonce]);

  const onSave = async () => {
    if (!id) return;
    if (unpublishedDraft && draftContentHash) {
      const incoming = await sha256Hex(content);
      if (incoming === draftContentHash) {
        message.warning('失败草稿原文未改动，请编辑后再保存');
        return;
      }
    }
    setSaving(true);
    try {
      const plan = await savePlan(id, {
        content_md: content,
        expected_revision: planRevision,
        ...(unpublishedDraft && draftRevision != null
          ? { expected_draft_revision: draftRevision }
          : {}),
      });
      applyPlan(plan);
      setFailReason(null);
      message.success(plan.truncated ? '已保存（异常超长已安全截断）' : '已保存');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '保存失败';
      message.error(msg);
    } finally {
      setSaving(false);
    }
  };

  const onConfirmNext = async () => {
    if (!id) return;
    // 目录可能已由服务端任务生成；以最新项目进度为准，避免重复弹出旧配置。
    const project = await fetchProject(id).catch(() => null);
    const latestReached = project
      ? resolveReachedWritingStep(project.current_step)
      : reachedStep;
    if (project) setReachedStep(latestReached);
    if (latestReached === 'outline' || latestReached === 'write') {
      setCatalogOpen(false);
      navigate(`/bids/${id}/outline`);
      return;
    }
    if (!content.trim()) {
      message.warning('请先编写或生成规划内容');
      return;
    }
    // 失败/未发布草稿：须有实质正文才可进目录配置
    if ((failReason || unpublishedDraft) && !isSubstantialPlanContent(content)) {
      message.warning('规划未完整发布，请编辑充实正文后保存，或重新生成');
      return;
    }
    setCatalogOpen(true);
  };

  const onCatalogOk = async (values: {
    catalog_style: string;
    catalog_level: number;
    chapter_depths: Record<string, number>;
    catalog_chapters: string[];
  }) => {
    if (!id) return;
    setSaving(true);
    try {
      setCatalogStyle(values.catalog_style);
      setCatalogLevel(values.catalog_level);
      setChapterDepths(values.chapter_depths);
      await savePlan(id, {
        content_md: content,
        expected_revision: planRevision,
        ...(unpublishedDraft && draftRevision != null
          ? { expected_draft_revision: draftRevision }
          : {}),
        catalog_style: values.catalog_style,
        catalog_level: values.catalog_level,
        chapter_depths: values.chapter_depths,
        catalog_chapters: values.catalog_chapters,
      });
      setSavedContent(content);
      try {
        await confirmPlan(id);
      } catch (err) {
        if (err instanceof ApiError && err.code === 40051) {
          const ok = await new Promise<boolean>((resolve) => {
            modal.confirm({
              title: '规划结构不完整',
              content: `${err.message} 仍要进入目录？此次覆盖将被审计记录。`,
              okText: '仍要进入',
              cancelText: '返回修改',
              onOk: () => resolve(true),
              onCancel: () => resolve(false),
            });
          });
          if (!ok) return;
          await confirmPlan(id, { acknowledge_plan_override: true });
        } else {
          throw err;
        }
      }
      setCatalogOpen(false);
      navigate(`/bids/${id}/outline`);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '无法进入下一步';
      message.error(msg);
    } finally {
      setSaving(false);
    }
  };

  const toggleCtx = (key: CtxKey) => {
    setCtxOpen((prev) => (prev === key ? null : key));
  };

  const planOutline = extractPlanOutline(content);

  const catalogChapters = useMemo(
    () =>
      resolveCatalogChapters({
        basisMode,
        scoreNames: scoreItems.map((s) => s.name),
        catalogLines,
        planMd: content,
      }),
    [basisMode, scoreItems, catalogLines, content],
  );

  const jumpToOutline = (index: number) => {
    setViewMode('preview');
    window.setTimeout(() => {
      document
        .getElementById(`plan-outline-${index}`)
        ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 60);
  };

  const statusHint =
    streamPhase === 'queued'
      ? '排队/连接模型中…'
      : streamPhase === 'streaming'
        ? '输出中…'
        : generating
          ? '项目规划生成中，请勿离开…'
          : null;
  const canBrowseOutline = reachedStep === 'outline' || reachedStep === 'write';

  return (
    <WritingShell
      step="plan"
      bidId={id}
      reached={reachedStep}
      footer={
        <WritingFooterBar
          left={
            <Dropdown
              menu={{
                items: [
                  {
                    key: 'extract',
                    label: '提取基础信息',
                    onClick: () => {
                      if (!id) return;
                      confirmProjectRollback({
                        projectId: id,
                        to: 'extract',
                        onDone: () => navigate(`/bids/${id}/extract`),
                        message,
                        modal,
                      });
                    },
                  },
                ],
              }}
            >
              <Button icon={<DownOutlined />} disabled={generating}>
                回退
              </Button>
            </Dropdown>
          }
          center={
            generating ? (
              <JobProgressHint
                text={statusHint || '项目规划生成中，请勿离开…'}
                onCancel={() => {
                  const jobId = activeJobIdRef.current;
                  if (!jobId) {
                    message.info('正在请求取消…');
                    return;
                  }
                  void cancelJob(jobId)
                    .then(() => message.success('已请求取消'))
                    .catch((e) =>
                      message.error(e instanceof ApiError ? e.message : '取消失败'),
                    );
                }}
              />
            ) : (
              <Space>
                <ModelSelect
                  providers={providers}
                  value={modelRef}
                  onChange={(v) => setModelRef(v || undefined)}
                  size="small"
                  placeholder="默认模型"
                  style={{ width: 200 }}
                />
                <Button
                  icon={<ReloadOutlined />}
                  loading={generating}
                  onClick={() => void onGenerate()}
                >
                  {empty ? '生成规划' : '重新生成'}
                </Button>
                <Button
                  onClick={() => void onSave()}
                  loading={saving}
                  disabled={generating || loadFailed}
                >
                  保存
                </Button>
                <Button
                  type="primary"
                  loading={saving}
                  disabled={
                    generating ||
                    (!canBrowseOutline &&
                      (loadFailed ||
                        ((Boolean(failReason) || unpublishedDraft) &&
                          !isSubstantialPlanContent(content))))
                  }
                  onClick={() => void onConfirmNext()}
                >
                  {canBrowseOutline ? '查看方案目录' : '生成方案目录'}
                </Button>
              </Space>
            )
          }
        />
      }
    >
      <Spin spinning={loading} className="plan-spin" wrapperClassName="plan-spin">
        <div className={`writing-split has-aside plan-layout${generating ? ' is-generating' : ''}`}>
          <aside className="wc-side-nav plan-context-nav">
            <div className="wc-side-title" title={projectTitle}>
              {projectTitle || '本方案'}
            </div>
            <div style={{ padding: '8px 12px 4px', fontSize: 12 }}>
              <div style={{ color: 'var(--color-text-secondary)', marginBottom: 4 }}>引用知识库</div>
              <PlanKnowledgeReadonly projectId={id} knowledgeIds={knowledgeIds} />
            </div>
            <button
              type="button"
              className={`wc-side-group-head ${outlineOpen ? 'is-open' : ''}`}
              onClick={() => setOutlineOpen((v) => !v)}
            >
              <span>规划大纲</span>
              {outlineOpen ? <DownOutlined /> : <RightOutlined />}
            </button>
            {outlineOpen ? (
              <div className="plan-context-body plan-outline-body">
                {planOutline.length ? (
                  <ul className="plan-outline-list">
                    {planOutline.map((item, index) => (
                      <li key={`${item.level}-${index}-${item.title}`}>
                        <button
                          type="button"
                          className={`plan-outline-item level-${item.level}`}
                          title={item.title}
                          onClick={() => jumpToOutline(index)}
                        >
                          {item.title}
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <span className="meta">
                    {generating ? '生成中，大纲将随正文出现…' : '暂无大纲（生成或编辑标题后显示）'}
                  </span>
                )}
              </div>
            ) : null}
            <button
              type="button"
              className={`wc-side-group-head ${ctxOpen === 'score' ? 'is-open' : ''}`}
              onClick={() => toggleCtx('score')}
            >
              <span>按技术评分项</span>
              {ctxOpen === 'score' ? <DownOutlined /> : <RightOutlined />}
            </button>
            {ctxOpen === 'score' ? (
              <div className="plan-context-body">
                {scoreItems.length ? (
                  <Table
                    size="small"
                    pagination={false}
                    rowKey="id"
                    dataSource={scoreItems}
                    columns={[
                      { title: '名称', dataIndex: 'name', ellipsis: true },
                      { title: '分', dataIndex: 'points', width: 48 },
                    ]}
                  />
                ) : (
                  <span className="meta">暂无评分项</span>
                )}
              </div>
            ) : null}
            <button
              type="button"
              className={`wc-side-group-head ${ctxOpen === 'overview' ? 'is-open' : ''}`}
              onClick={() => toggleCtx('overview')}
            >
              <span>工程概况</span>
              {ctxOpen === 'overview' ? <DownOutlined /> : <RightOutlined />}
            </button>
            {ctxOpen === 'overview' ? (
              <pre className="plan-context-body pre">
                {overview.trim() || '暂无概况'}
              </pre>
            ) : null}
            <button
              type="button"
              className={`wc-side-group-head ${ctxOpen === 'boq' ? 'is-open' : ''}`}
              onClick={() => toggleCtx('boq')}
            >
              <span>工程量清单</span>
              {ctxOpen === 'boq' ? <DownOutlined /> : <RightOutlined />}
            </button>
            {ctxOpen === 'boq' ? (
              <div className="plan-context-body">
                {boqItems.length ? (
                  <Table
                    size="small"
                    pagination={{ pageSize: 6, size: 'small' }}
                    rowKey={(_, i) => String(i)}
                    dataSource={boqItems}
                    scroll={{ x: true }}
                    columns={[
                      { title: '名称', dataIndex: 'name', ellipsis: true },
                      { title: '量', dataIndex: 'qty', width: 56 },
                      { title: '限价', dataIndex: 'price', width: 64 },
                    ]}
                  />
                ) : (
                  <pre className="pre" style={{ margin: 0, whiteSpace: 'pre-wrap' }}>
                    {boqText.trim() || '暂无清单'}
                  </pre>
                )}
              </div>
            ) : null}
          </aside>

          <div className="wc-doc-panel">
            {failReason && !generating ? (
              <Alert
                type="warning"
                showIcon
                style={{ margin: '8px 12px 0' }}
                message={`生成未完整发布：${failReason}`}
                description="已保留草稿预览。请编辑充实后保存，或重新生成后再进入目录。"
              />
            ) : null}
            <div className="wc-doc-head">
              <strong>项目规划</strong>
              <Space size="middle">
                <span className="meta">
                  {content.length} 字
                  {truncated ? ' · 已安全截断' : ''}
                  {streamPhase === 'queued' ? ' · 排队中' : ''}
                  {streamPhase === 'streaming' ? ' · 输出中' : ''}
                </span>
                <Segmented
                  size="small"
                  value={viewMode}
                  disabled={generating && !content.trim()}
                  onChange={(v) => setViewMode(v as ViewMode)}
                  options={[
                    { label: '预览', value: 'preview' },
                    { label: '编辑', value: 'edit' },
                  ]}
                />
              </Space>
            </div>
            {loadFailed && !generating ? (
              <div style={{ padding: '24px 12px', textAlign: 'center' }}>
                <p className="meta">规划加载失败，可能是网络波动。服务端正式稿未受影响。</p>
                <Button icon={<ReloadOutlined />} onClick={onRetryLoad}>
                  重试加载
                </Button>
              </div>
            ) : generating && !content.trim() ? (
              <div className="plan-stream-placeholder meta" style={{ padding: '24px 12px' }}>
                <Spin size="small" />{' '}
                {streamPhase === 'streaming' ? '正在写入…' : '排队中，即将开始输出…'}
              </div>
            ) : null}
            {!loadFailed &&
              (viewMode === 'preview' ? (
                <PlanMarkdownPreview
                  content={generating ? previewContent : content}
                  emptyHint="点击生成或切换到编辑编写项目规划"
                />
              ) : (
                <Input.TextArea
                  value={content}
                  onChange={(e) => setContent(e.target.value)}
                  className="wc-doc-editor"
                  autoSize={{ minRows: 22 }}
                  placeholder="在此编写或粘贴项目规划 Markdown…"
                  disabled={generating}
                />
              ))}
          </div>
        </div>
      </Spin>

      <CatalogConfigModal
        open={catalogOpen && !canBrowseOutline}
        confirmLoading={saving}
        chapters={catalogChapters}
        initialStyle={catalogStyle}
        initialLevel={catalogLevel}
        initialDepths={chapterDepths}
        onCancel={() => setCatalogOpen(false)}
        onOk={(values) => void onCatalogOk(values)}
      />
    </WritingShell>
  );
}
