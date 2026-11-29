import { App } from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ApiError,
  fetchProject,
  generatePlan,
  getPlan,
  listAiProviders,
  savePlan,
  type BoqItem,
  type PlanPublic,
  type ProviderPublic,
} from '../../../api/client';
import type { WritingStep } from '../../../layouts/WritingShell';
import type { ScoreItem } from '../../../utils/scoreItems';
import { clearJob, rememberJob } from '../jobSession';
import { resolveReachedWritingStep } from '../resolveReachedWritingStep';
import {
  loadPlanParseContext,
  PLAN_POLL_MS,
  planDisplayContent,
  sha256Hex,
  waitPlanJobDone,
  type PlanLoadResult,
  type PlanViewMode,
} from './planHelpers';

/**
 * Step2 规划页数据：加载、生成（Worker 流式落库 + 短轮询 + Job 终态 SSE/轮询）、保存。
 */
export function usePlanData(id: string) {
  const { message } = App.useApp();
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
  const [overview, setOverview] = useState('');
  const [scoreItems, setScoreItems] = useState<ScoreItem[]>([]);
  const [boqItems, setBoqItems] = useState<BoqItem[]>([]);
  const [boqText, setBoqText] = useState('');
  const [basisMode, setBasisMode] = useState<string | null>(null);
  const [catalogLines, setCatalogLines] = useState<string[]>([]);
  const [catalogStyle, setCatalogStyle] = useState('通用');
  const [catalogLevel, setCatalogLevel] = useState(3);
  const [chapterDepths, setChapterDepths] = useState<Record<string, number>>({});
  /** 默认预览：生成中看层级；改稿切编辑 */
  const [viewMode, setViewMode] = useState<PlanViewMode>('preview');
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

  // 非生成态预览与正文同步：渲染期镜像；生成态才节流
  if (!generating && previewContent !== content) {
    setPreviewContent(content);
  }
  useEffect(() => {
    if (!generating) return;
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
      const ctx = await loadPlanParseContext(id);
      if (ctx) {
        setOverview(ctx.overview);
        setBasisMode(ctx.basisMode);
        setCatalogLines(ctx.catalogLines);
        setScoreItems(ctx.scoreItems);
        setBoqItems(ctx.boqItems);
        setBoqText(ctx.boqText);
      } else {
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
      const job = await waitPlanJobDone(job_id);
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
  }, [id, loadPlan, message, modelRef, pollPlanWhileGenerating]);

  // 加载失败重试：复位一次性守卫，经 retryNonce 重跑进页逻辑（含生成中恢复分支）
  const onRetryLoad = () => {
    autoStartedRef.current = false;
    setRetryNonce((n) => n + 1);
  };

  // 进页：加载；仅明确无规划（404）时自动开流一次；加载失败绝不自动付费
  // 换项目或手动重试时先清空正文（渲染期复位，避免 effect 内同步 setState）
  const loadKey = `${id}|${retryNonce}`;
  const [prevLoadKey, setPrevLoadKey] = useState(loadKey);
  if (loadKey !== prevLoadKey) {
    setPrevLoadKey(loadKey);
    if (id) {
      setContent('');
      setSavedContent('');
      setEmpty(true);
    }
  }

  useEffect(() => {
    if (!id) return;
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

  return {
    ...{ content, setContent, savedContent, setSavedContent, loading, generating, streamPhase },
    ...{ saving, setSaving, empty, truncated, projectTitle, knowledgeIds },
    ...{ reachedStep, setReachedStep, overview, scoreItems, boqItems, boqText },
    ...{ basisMode, catalogLines, catalogStyle, setCatalogStyle, catalogLevel, setCatalogLevel },
    ...{ chapterDepths, setChapterDepths, viewMode, setViewMode, previewContent },
    ...{ planRevision, modelRef, setModelRef, providers, loadFailed, failReason },
    ...{ unpublishedDraft, draftRevision, activeJobIdRef, onGenerate, onRetryLoad, onSave },
  };
}

export type PlanData = ReturnType<typeof usePlanData>;
