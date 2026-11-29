import { useEffect, useRef } from 'react';
import { App, Upload } from 'antd';
import { ApiError, fetchProject, getParseResult, type JobPublic, listProjectActiveJobs, listProjectSources, reExtractParseStructure, startProjectParse, uploadProjectSource, waitJobTerminal } from '../../../api/client';
import { coerceBizKey, coerceSubtype, EngineeringIndustry, guessBiz } from './bizIndustry';
import { PARSE_JOB_TYPES, readParsePreview } from './parsePreview';
import { readParseQuality } from './parseQuality';
import type { EntryDraft } from './useEntryDraft';
import type { useEntryParseApply } from './useEntryParseApply';

/** 解析流程：上传、开始/重试解析、结构重抽，以及进入页面时恢复源文件与解析结果 */
export function useEntryParse(
  d: EntryDraft,
  { applyParseResult, applyJobPreview }: ReturnType<typeof useEntryParseApply>,
) {
  const { message, modal } = App.useApp();
  const {
    routeId,
    projectId,
    extractMode,
    model,
    setBizKey,
    setBizSubtype,
    setBizDetail,
    title,
    setTitle,
    setKnowledgeIds,
    fileName,
    setFileName,
    sourceKind,
    setSourceKind,
    sourceFileId,
    setSourceFileId,
    setRecognizing,
    setExtracted,
    setJobStatus,
    setParseError,
    setProjectParseStatus,
    setLastParseTier,
    setParsePreview,
  } = d;

  const finishParseJob = async (
    job: JobPublic,
    displayName: string,
    tier: 'light' | 'quality',
  ) => {
    setJobStatus(job.status);
    if (job.status === 'failed') {
      const err =
        job.error ||
        '解析失败。可改用 Markdown 上传或下方手动补录，不会堵死流程。';
      setParseError(err);
      message.warning(err);
      return;
    }
    const id = projectId || routeId;
    if (!id) return;
    const result = await getParseResult(id);
    applyParseResult(result, displayName);
    setLastParseTier(tier);
    setParsePreview(readParsePreview(job.result));
    const q = readParseQuality(result);
    if (q.completeness === 'partial') {
      setJobStatus('partial');
      setProjectParseStatus('partial');
      message.warning(
        q.completenessReasons.length
          ? `解析部分完成：${q.completenessReasons.join('；')}`
          : '解析部分完成，请核验概况与评分后继续',
      );
    } else {
      setProjectParseStatus('succeeded');
      message.success(tier === 'light' ? '结构重抽完成' : '解析完成');
    }
  };

  const runParse = async (opts: {
    kind: 'original' | 'md';
    sourceId: string;
    displayName: string;
  }) => {
    const id = projectId || routeId;
    if (!id) {
      message.error('项目尚未创建完成，请稍后重试');
      return;
    }
    if (!opts.sourceId) {
      message.warning('请先上传招标文件');
      return;
    }
    setRecognizing(true);
    setParseError(null);
    setJobStatus('pending');
    setParsePreview(null);
    setExtracted(false);
    try {
      const mode = opts.kind === 'md' ? 'markdown' : 'mineru';
      const started = await startProjectParse(id, {
        mode,
        source_file_id: opts.sourceId,
        quality_tier: extractMode,
        model_tier: model,
      });
      setJobStatus(started.parse_status || 'running');
      const job = await waitJobTerminal(started.job_id, {
        timeoutMs: 12 * 60 * 1000,
        onUpdate: applyJobPreview,
      });
      await finishParseJob(job, opts.displayName, extractMode);
    } catch (err) {
      // 业务失败才标 failed；传输层异常保留 pending/running，便于重试
      const msg = err instanceof ApiError ? err.message : '服务暂不可用，请检查本地 API';
      setParseError(msg);
      if (err instanceof ApiError) {
        setJobStatus('failed');
      }
      message.error(msg);
    } finally {
      setRecognizing(false);
    }
  };

  const startOrRetryParse = () => {
    if (!sourceFileId || !sourceKind) {
      message.warning('请先上传招标文件或 Markdown');
      return;
    }
    void runParse({
      kind: sourceKind,
      sourceId: sourceFileId,
      displayName: fileName || '招标文件',
    });
  };

  /** 复用已落盘 MD 重抽；默认 light；quality 整理概况；refreshScores 重抽评分 */
  const runReExtractStructure = async (opts?: {
    refreshScores?: boolean;
    qualityTier?: 'light' | 'quality';
  }) => {
    const id = projectId || routeId;
    if (!id) {
      message.error('项目尚未创建完成，请稍后重试');
      return;
    }
    const refreshScores = Boolean(opts?.refreshScores);
    const qualityTier = opts?.qualityTier ?? 'light';
    setRecognizing(true);
    setParseError(null);
    setJobStatus('pending');
    setParsePreview(null);
    try {
      const started = await reExtractParseStructure(id, {
        ...(refreshScores
          ? { refresh_scores: true, model_tier: model }
          : { quality_tier: qualityTier, model_tier: model }),
      });
      setJobStatus(started.parse_status || 'running');
      const job = await waitJobTerminal(started.job_id, {
        timeoutMs: refreshScores || qualityTier === 'quality' ? 5 * 60 * 1000 : 2 * 60 * 1000,
        onUpdate: applyJobPreview,
      });
      if (job.status === 'failed') {
        const err = job.error || '重抽结构失败';
        setParseError(err);
        message.warning(err);
        return;
      }
      const result = await getParseResult(id);
      applyParseResult(result, fileName || title || '招标文件');
      setLastParseTier(refreshScores ? 'quality' : qualityTier);
      setParsePreview(readParsePreview(job.result));
      const q = readParseQuality(result);
      if (q.completeness === 'partial') {
        setJobStatus('partial');
        setProjectParseStatus('partial');
        message.warning(
          q.completenessReasons.length
            ? `重抽部分完成：${q.completenessReasons.join('；')}`
            : '重抽部分完成，请核验后继续',
        );
      } else {
        setProjectParseStatus('succeeded');
        message.success(
          refreshScores
            ? '已重抽评分项（调用模型）'
            : qualityTier === 'quality'
              ? '已重抽概况与结构'
              : '已重抽目录与清单',
        );
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '服务暂不可用，请检查本地 API';
      setParseError(msg);
      if (err instanceof ApiError) {
        setJobStatus('failed');
      }
      message.error(msg);
    } finally {
      setRecognizing(false);
    }
  };

  const confirmRefreshScores = () => {
    modal.confirm({
      title: '重抽评分（调用 LLM）',
      content:
        '将按当前模型档调用大模型重新抽取评分项，并覆盖现有评分。会消耗 Token 额度；概况与目录/清单会保留（目录/清单仍会轻量重抽）。是否继续？',
      okText: '确认重抽评分',
      cancelText: '取消',
      onOk: () => runReExtractStructure({ refreshScores: true }),
    });
  };

  const onUpload = (file: File) => {
    if (file.size > 200 * 1024 * 1024) {
      message.error('单文件最大 200MB');
      return Upload.LIST_IGNORE;
    }
    const id = projectId || routeId;
    if (!id) {
      message.error('项目尚未创建完成，请稍后重试');
      return Upload.LIST_IGNORE;
    }
    const ext = file.name.toLowerCase().split('.').pop() || '';
    const kind: 'original' | 'md' =
      ext === 'md' || ext === 'markdown' || ext === 'txt' ? 'md' : 'original';
    setFileName(file.name);
    setSourceKind(kind);
    setSourceFileId(null);
    setExtracted(false);
    setParseError(null);
    setJobStatus(null);
    void (async () => {
      try {
        const uploaded = await uploadProjectSource(id, kind, file);
        setSourceFileId(uploaded.id);
        setSourceKind(kind);
        setFileName(uploaded.original_name);
        // 上传仅落盘，不自动解析；可用文件名先猜类型
        setBizKey((prev) =>
          !prev || prev === EngineeringIndustry.其他
            ? guessBiz(uploaded.original_name)
            : prev,
        );
        message.success('文件已上传，请点击「开始解析」');
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : '上传失败';
        message.error(msg);
        setFileName('');
        setSourceKind(null);
      }
    })();
    return false;
  };

  // 恢复流程仅随项目 id 触发；非稳定的回调经 ref 读取最新闭包，避免每次渲染重跑
  const latestRef = useRef({ applyParseResult, applyJobPreview, finishParseJob });
  useEffect(() => {
    latestRef.current = { applyParseResult, applyJobPreview, finishParseJob };
  });

  // 已有项目：回填标题/类型；并恢复源文件与解析结果（避免切页丢失）
  useEffect(() => {
    const id = projectId || routeId;
    if (!id) return;
    let cancelled = false;
    (async () => {
      try {
        const [project, sources] = await Promise.all([
          fetchProject(id),
          listProjectSources(id),
        ]);
        if (cancelled) return;
        setTitle((t) => t || project.title);
        setBizKey((prev) => prev || coerceBizKey(project.biz_type) || '');
        setBizSubtype((prev) => prev || coerceSubtype(project.biz_subtype) || '');
        setBizDetail((prev) => prev || project.biz_detail || '');
        setKnowledgeIds(project.knowledge_ids ?? []);
        setProjectParseStatus(project.parse_status ?? null);

        const primary =
          sources.find((s) => s.kind === 'original') ||
          sources.find((s) => s.kind === 'md') ||
          sources[0];
        if (primary) {
          setSourceFileId(primary.id);
          setFileName(primary.original_name);
          setSourceKind(primary.kind === 'md' ? 'md' : 'original');
        }

        try {
          const result = await getParseResult(id);
          if (cancelled) return;
          const existingBiz = coerceBizKey(project.biz_type) || undefined;
          latestRef.current.applyParseResult(result, primary?.original_name || project.title, {
            preferExistingBiz: Boolean(existingBiz && existingBiz !== EngineeringIndustry.其他),
            existingBiz,
            silent: true,
          });
          if (
            project.parse_status === 'succeeded' ||
            project.parse_status === 'manual' ||
            project.parse_status === 'partial'
          ) {
            setJobStatus(project.parse_status);
          } else if (project.parse_status === 'running' || project.parse_status === 'pending') {
            setJobStatus(project.parse_status);
          } else if (result) {
            const q = readParseQuality(result);
            setJobStatus(q.completeness === 'partial' ? 'partial' : 'succeeded');
          }
        } catch (err) {
          // 40430：尚无解析结果，仅保留已上传源文件
          if (!(err instanceof ApiError && err.code === 40430)) {
            /* 非阻断 */
          }
        }

        // 刷新续接：挂接进行中的解析 Job，继续收模块 preview
        try {
          const active = await listProjectActiveJobs(id);
          if (cancelled) return;
          const parseJob = (active.items || []).find((j) => PARSE_JOB_TYPES.has(j.type));
          if (parseJob) {
            setRecognizing(true);
            setJobStatus(parseJob.status);
            latestRef.current.applyJobPreview(parseJob);
            const job = await waitJobTerminal(parseJob.id, {
              timeoutMs: 12 * 60 * 1000,
              onUpdate: (j) => {
                if (!cancelled) latestRef.current.applyJobPreview(j);
              },
            });
            if (cancelled) return;
            await latestRef.current.finishParseJob(
              job,
              primary?.original_name || project.title || '招标文件',
              'quality',
            );
            setRecognizing(false);
          }
        } catch {
          if (!cancelled) setRecognizing(false);
        }
      } catch {
        // 非阻断：页面仍可继续上传/补录
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [
    projectId,
    routeId,
    setTitle,
    setBizKey,
    setBizSubtype,
    setBizDetail,
    setKnowledgeIds,
    setProjectParseStatus,
    setSourceFileId,
    setFileName,
    setSourceKind,
    setJobStatus,
    setRecognizing,
  ]);

  return { startOrRetryParse, runReExtractStructure, confirmRefreshScores, onUpload };
}
