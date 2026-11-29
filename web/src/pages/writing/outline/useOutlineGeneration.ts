import { App } from 'antd';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { NavigateFunction } from 'react-router-dom';
import {
  ApiError,
  cancelJob,
  fetchProject,
  generateOutline,
  generateOutlinePipeline,
  getPlan,
  listAiProviders,
  type OutlineDirectionPublic,
  type OutlineNodePublic,
  type ProviderPublic,
} from '../../../api/client';
import { schemeCoverageWarnText } from '../../../utils/scoreCoverage';
import { clearJob, rememberJob } from '../jobSession';
import {
  attachOutlineJob,
  OUTLINE_JOB_WATCH_MS,
  resolveOutlineActiveJob,
  type OutlineGenPhase,
} from '../outlineJobAttach';
import { readOutlineRunSnapshot, type OutlineDraftNode } from '../outlineRunSnapshot';
import { resolveReachedWritingStep } from '../resolveReachedWritingStep';
import {
  outlineStatusHint,
  pickDisplayDirections,
  pickDisplayTree,
} from './outlineDisplay';
import type { OutlineData } from './useOutlineData';

/**
 * 目录生成编排：方向+目录流水线 / 仅重生目录的 Job 观察、预览增量快照、取消、
 * 刷新后恢复后台活跃 Job（页面挂载引导也在此，因其结尾要刷新正式数据）。
 */
export function useOutlineGeneration(id: string, data: OutlineData, navigate: NavigateFunction) {
  const { message } = App.useApp();
  const {
    tree,
    directions,
    scoreItems,
    setTree,
    setSavedTreeSig,
    setDirections,
    setEmpty,
    setProjectTitle,
    setReachedStep,
    setWordLengthMode,
    setSegmentWords,
    loadOutline,
    loadDirections,
    loadParseContext,
  } = data;
  // 挂载引导里 await 之后才读评分项，必须取最新值，否则拿到的是首次渲染的空数组
  const scoreItemsRef = useRef(scoreItems);
  useEffect(() => {
    scoreItemsRef.current = scoreItems;
  }, [scoreItems]);
  /** 生成中未发布预览（来自 Job.result 累计快照） */
  const [previewDirections, setPreviewDirections] = useState<OutlineDirectionPublic[]>([]);
  const [previewTree, setPreviewTree] = useState<OutlineNodePublic[]>([]);
  const previewSeqRef = useRef(0);
  const [coverageHint, setCoverageHint] = useState<string | null>(null);
  const [schemeCoverage, setSchemeCoverage] = useState<number | null>(null);
  const [unmappedScoreIds, setUnmappedScoreIds] = useState<string[] | null>(null);
  const [previewUnpublished, setPreviewUnpublished] = useState(false);
  const [genPhase, setGenPhase] = useState<OutlineGenPhase>('idle');
  const [modelRef, setModelRef] = useState<string | undefined>();
  const [providers, setProviders] = useState<ProviderPublic[]>([]);
  const activeJobIdRef = useRef<string | null>(null);
  const recoveringRef = useRef(false);
  /** 防双击/StrictMode 连投两个 Job */
  const generateInFlightRef = useRef(false);
  /** 用户已点取消：冻结预览增量，避免「取消后仍在刷字」的错觉 */
  const cancelRequestedRef = useRef(false);
  const [cancelPending, setCancelPending] = useState(false);

  useEffect(() => {
    void listAiProviders()
      .then(setProviders)
      .catch(() => setProviders([]));
  }, []);

  const generating = genPhase !== 'idle' && genPhase !== 'reconnecting';
  const watching = genPhase !== 'idle';
  const displayDirections = pickDisplayDirections({
    watching,
    previewUnpublished,
    preview: previewDirections,
    formal: directions,
  });
  const displayTree = pickDisplayTree({
    watching,
    genPhase,
    previewUnpublished,
    preview: previewTree,
    formal: tree,
  });
  const statusHint = outlineStatusHint(genPhase, cancelPending);

  const schemeWarnBanner = useMemo(
    () => schemeCoverageWarnText(schemeCoverage, unmappedScoreIds, scoreItems),
    [schemeCoverage, unmappedScoreIds, scoreItems],
  );
  const coverageBanner = schemeWarnBanner || coverageHint;

  const applyRunSnapshot = useCallback((result: unknown) => {
    if (cancelRequestedRef.current) return;
    const snap = readOutlineRunSnapshot(result, { minSeq: previewSeqRef.current });
    if (snap.seq > 0 && snap.seq < previewSeqRef.current) return;
    if (snap.seq > previewSeqRef.current) {
      previewSeqRef.current = snap.seq;
    }
    if (snap.stage) setGenPhase(snap.stage);
    if (snap.directions.length) {
      setPreviewDirections(
        snap.directions.map((d) => ({
          id: d.id,
          sort: d.sort,
          title: d.title,
          content_md: d.content_md,
          catalog_style: null,
          catalog_level: null,
          extra_require: null,
          preview_json: null,
        })),
      );
      setPreviewUnpublished(true);
    }
    if (snap.nodes.length) {
      const toPublic = (n: OutlineDraftNode): OutlineNodePublic => ({
        id: n.id,
        parent_id: n.parent_id,
        title: n.title,
        level: n.level,
        target_words: 0,
        sort: n.sort,
        score_refs: n.score_refs ?? null,
        children: (n.children || []).map(toPublic),
      });
      setPreviewTree(snap.nodes.map(toPublic));
      setPreviewUnpublished(true);
    }
    if (typeof snap.scheme_coverage === 'number') {
      setSchemeCoverage(snap.scheme_coverage);
      setUnmappedScoreIds(snap.unmapped_score_ids ?? null);
    }
    if (snap.coverage_hint) setCoverageHint(snap.coverage_hint);
    else if (typeof snap.leaf_inherited_coverage === 'number' && snap.leaf_inherited_coverage < 0.7) {
      setCoverageHint(
        `叶节点有效评分覆盖约 ${Math.round(snap.leaf_inherited_coverage * 100)}%，请人工核对`,
      );
    }
  }, []);

  useEffect(() => {
    setTree([]);
    setSavedTreeSig('[]');
    setDirections([]);
    setEmpty(true);
    void (async () => {
      await Promise.all([loadOutline(), loadDirections(), loadParseContext()]);
      if (!id) return;
      try {
        const p = await fetchProject(id);
        setProjectTitle(p.title || '');
        setReachedStep(resolveReachedWritingStep(p.current_step));
      } catch {
        /* 标题可选 */
      }
      try {
        const plan = await getPlan(id);
        if (plan.word_length_mode === 'fixed' || plan.word_length_mode === 'smart') {
          setWordLengthMode(plan.word_length_mode);
        }
        if (typeof plan.segment_word_count === 'number' && plan.segment_word_count > 0) {
          setSegmentWords(plan.segment_word_count);
        }
      } catch {
        /* 规划可能尚未创建 */
      }
      // 刷新恢复：session 或服务端活跃 Job
      if (recoveringRef.current) return;
      const active = await resolveOutlineActiveJob(id);
      if (!active) return;
      recoveringRef.current = true;
      setGenPhase(active.phase);
      activeJobIdRef.current = active.job.id;
      applyRunSnapshot(active.job.result);
      let keepWatch = false;
      try {
        const job = await attachOutlineJob({
          projectId: id,
          jobId: active.job.id,
          timeoutMs: OUTLINE_JOB_WATCH_MS,
          onUpdate: (j) => {
            applyRunSnapshot(j.result);
          },
          onReconnect: () => setGenPhase('reconnecting'),
        });
        if (job.status === 'cancelled') {
          message.info('已取消生成');
          setPreviewUnpublished(true);
        } else if (job.status !== 'succeeded') {
          message.error(job.error || '任务失败');
          setPreviewUnpublished(true);
        } else if (active.job.type === 'gen_outline_pipeline') {
          await loadDirections();
          await loadOutline();
          setPreviewUnpublished(false);
          setPreviewDirections([]);
          setPreviewTree([]);
          const cov = readOutlineRunSnapshot(job.result);
          if (typeof cov.scheme_coverage === 'number') {
            setSchemeCoverage(cov.scheme_coverage);
            setUnmappedScoreIds(cov.unmapped_score_ids ?? null);
          }
          const schemeWarn = schemeCoverageWarnText(
            cov.scheme_coverage,
            cov.unmapped_score_ids,
            scoreItemsRef.current,
          );
          if (schemeWarn || cov.coverage_hint) {
            const hint = schemeWarn || cov.coverage_hint!;
            setCoverageHint(hint);
            message.warning(hint);
          } else if (
            typeof cov.leaf_inherited_coverage === 'number' &&
            cov.leaf_inherited_coverage < 0.7
          ) {
            const hint = `目录已生成；叶节点有效评分覆盖约 ${Math.round(cov.leaf_inherited_coverage * 100)}%，请人工核对`;
            setCoverageHint(hint);
            message.warning(hint);
          } else {
            setCoverageHint(null);
            setSchemeCoverage(null);
            setUnmappedScoreIds(null);
            message.success('目录已生成');
          }
        } else if (active.phase === 'directions') {
          await loadDirections();
          message.success('编写方向已生成');
        } else if (active.phase === 'tree') {
          await loadOutline();
          setPreviewUnpublished(false);
          setPreviewTree([]);
          message.success('目录已生成');
        } else if (active.phase === 'alloc') {
          message.success('篇幅已分配');
          navigate(`/bids/${id}/write`);
        }
      } catch (err) {
        keepWatch = true;
        setGenPhase('reconnecting');
        setPreviewUnpublished(true);
        message.warning(err instanceof ApiError ? err.message : '连接中断，可刷新继续跟踪后台任务');
      } finally {
        recoveringRef.current = false;
        if (!keepWatch) {
          activeJobIdRef.current = null;
          setGenPhase('idle');
          // 成功路径已 load；此处仅兜底刷新，不再先清预览
          await Promise.all([loadOutline(), loadDirections()]);
        }
      }
    })();
  }, [
    id,
    loadOutline,
    loadDirections,
    loadParseContext,
    navigate,
    message,
    applyRunSnapshot,
    setTree,
    setSavedTreeSig,
    setDirections,
    setEmpty,
    setProjectTitle,
    setReachedStep,
    setWordLengthMode,
    setSegmentWords,
  ]);

  const onCancelGenerate = () => {
    const jobId = activeJobIdRef.current;
    if (!jobId) {
      message.info('任务尚未就绪，请稍后再取消');
      return;
    }
    cancelRequestedRef.current = true;
    setCancelPending(true);
    void cancelJob(jobId)
      .then(() => message.success('已停止接收新输出，正在终止任务…'))
      .catch((e) => {
        cancelRequestedRef.current = false;
        setCancelPending(false);
        message.error(e instanceof ApiError ? e.message : '取消失败');
      });
  };

  const onGenerate = async (mode: 'auto' | 'pipeline' | 'tree' = 'auto') => {
    if (!id || watching || generateInFlightRef.current) return;
    generateInFlightRef.current = true;
    // 正式方向表非空 → 仅重生树；否则走方向+树流水线
    const formalDirsExist = displayDirections.length > 0;
    const usePipeline =
      mode === 'pipeline' || (mode === 'auto' && !formalDirsExist);
    cancelRequestedRef.current = false;
    setCancelPending(false);
    setGenPhase(usePipeline ? 'directions' : 'tree');
    if (usePipeline) {
      setPreviewDirections([]);
    }
    setPreviewTree([]);
    setPreviewUnpublished(false);
    previewSeqRef.current = 0;
    setCoverageHint(null);
    let keepWatch = false;
    try {
      const { job_id } = usePipeline
        ? await generateOutlinePipeline(
            id,
            modelRef ? { model_ref: modelRef } : undefined,
          )
        : await generateOutline(
            id,
            modelRef ? { model_ref: modelRef } : undefined,
          );
      activeJobIdRef.current = job_id;
      rememberJob('outline', id, job_id);
      const job = await attachOutlineJob({
        projectId: id,
        jobId: job_id,
        timeoutMs: OUTLINE_JOB_WATCH_MS,
        onUpdate: (j) => {
          applyRunSnapshot(j.result);
        },
        onReconnect: () => setGenPhase('reconnecting'),
      });
      if (job.status === 'cancelled') {
        message.info('已取消生成');
        setPreviewUnpublished(true);
        await loadDirections();
        await loadOutline();
        return;
      }
      if (job.status !== 'succeeded') {
        message.error(job.error || '目录生成失败，可手动编辑后保存');
        setPreviewUnpublished(true);
        await loadDirections();
        await loadOutline();
        return;
      }
      // 先灌入正式表，再撤预览，避免右栏闪空像「又生成一遍」
      await loadDirections();
      await loadOutline();
      setPreviewUnpublished(false);
      setPreviewDirections([]);
      setPreviewTree([]);
      const cov = readOutlineRunSnapshot(job.result);
      if (typeof cov.scheme_coverage === 'number') {
        setSchemeCoverage(cov.scheme_coverage);
        setUnmappedScoreIds(cov.unmapped_score_ids ?? null);
      }
      const schemeWarn = schemeCoverageWarnText(
        cov.scheme_coverage,
        cov.unmapped_score_ids,
        scoreItems,
      );
      if (schemeWarn || cov.coverage_hint) {
        const hint = schemeWarn || cov.coverage_hint!;
        setCoverageHint(hint);
        message.warning(hint);
      } else if (
        typeof cov.leaf_inherited_coverage === 'number' &&
        cov.leaf_inherited_coverage < 0.7 &&
        cov.leaf_inherited_coverage >= 0
      ) {
        const hint = `目录已生成；叶节点有效评分覆盖约 ${Math.round(cov.leaf_inherited_coverage * 100)}%，请人工核对`;
        setCoverageHint(hint);
        message.warning(hint);
      } else {
        setCoverageHint(null);
        setSchemeCoverage(null);
        setUnmappedScoreIds(null);
        message.success(usePipeline ? '目录与编写方向已生成' : '目录已重新生成');
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === 40952) {
        keepWatch = false;
        setGenPhase('idle');
        activeJobIdRef.current = null;
        message.warning(err.message || '目录写入任务进行中，请稍后再试');
        return;
      }
      keepWatch = true;
      setGenPhase('reconnecting');
      setPreviewUnpublished(true);
      message.warning(
        err instanceof ApiError ? err.message : '生成观察中断，可刷新继续跟踪后台任务',
      );
    } finally {
      generateInFlightRef.current = false;
      if (!keepWatch) {
        activeJobIdRef.current = null;
        clearJob('outline', id);
        setGenPhase('idle');
        cancelRequestedRef.current = false;
        setCancelPending(false);
      }
    }
  };

  return {
    genPhase,
    setGenPhase,
    generating,
    watching,
    activeJobIdRef,
    previewTree,
    setPreviewTree,
    previewUnpublished,
    setPreviewUnpublished,
    displayDirections,
    displayTree,
    statusHint,
    coverageBanner,
    modelRef,
    setModelRef,
    providers,
    onCancelGenerate,
    onGenerate,
  };
}

export type OutlineGeneration = ReturnType<typeof useOutlineGeneration>;
