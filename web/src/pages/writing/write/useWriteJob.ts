import { App } from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ApiError,
  cancelJob,
  getJob,
  listAiProviders,
  listChapters,
  rewriteChapter,
  waitJobTerminalViaSse,
  writeChapters,
  type JobPublic,
  type ProviderPublic,
} from '../../../api/client';
import { collectLeafIds, findOutlineNode } from '../../../utils/outlineTreeOps';
import {
  clearJob,
  jobLengthOvershootWarning,
  jobOutcome,
  jobQualityFlagsWarning,
  jobResultErrors,
  rememberJob,
} from '../jobSession';
import { resolveWriteActiveJob } from '../writeJobAttach';
import {
  chapterNeedsBodyHydrate,
  isAbortError,
  isChapterDone,
  mergeChapterBodies,
  mergeChapterProgress,
} from './chapterProgress';
import type { WriteData } from './useWriteData';

/** 批量撰写可达数十分钟；须覆盖整本叶子生成。 */
const WRITE_JOB_TIMEOUT_MS = 2 * 60 * 60 * 1000;
/** 进度轮询间隔：用 summary 接口，避免高频拉全文。 */
const WRITE_PROGRESS_POLL_MS = 2000;

export type WriteLocks = { knowledgePolicyBusy: boolean; settingsSaving: boolean };

/**
 * 撰写 Job 编排：批量/单段生成、SSE 优先轮询兜底的进度观察、终止、进页恢复。
 * writeEpochRef 递增代数，保证终止后旧 runWriteJob.finally 不会清掉新一轮 writing。
 */
export function useWriteJob(id: string, data: WriteData, locks: WriteLocks) {
  const { message, modal } = App.useApp();
  const { tree, stats, chapterByNode, setChapters, bodyHydratePending, load } = data;
  const { knowledgePolicyBusy, settingsSaving } = locks;
  const [writing, setWriting] = useState(false);
  const [modelRef, setModelRef] = useState<string | undefined>();
  const [providers, setProviders] = useState<ProviderPublic[]>([]);
  const waitAbortRef = useRef<AbortController | null>(null);
  const currentJobIdRef = useRef<string | null>(null);
  /** 递增代数：终止后旧 runWriteJob.finally 不得清掉新一轮 writing */
  const writeEpochRef = useRef(0);
  const recoveringRef = useRef(false);
  /** 部分失败时保留错误条，避免被成功 toast 冲掉 */
  const [partialErrors, setPartialErrors] = useState<string[]>([]);
  /** 已请求取消、等待服务端落到终态 */
  const [stopping, setStopping] = useState(false);

  useEffect(() => {
    void listAiProviders()
      .then(setProviders)
      .catch(() => setProviders([]));
  }, []);

  const reportWriteJobResult = (job: JobPublic) => {
    if (job.status === 'cancelled') {
      message.info('已取消编写');
      setPartialErrors([]);
      return;
    }
    if (job.status === 'failed') {
      message.error(job.error || '编写失败');
      setPartialErrors([]);
      return;
    }
    const errors = jobResultErrors(job);
    const outcome = jobOutcome(job);
    if (outcome === 'succeeded_with_errors' || errors.length > 0) {
      setPartialErrors(errors);
      const preview = errors.slice(0, 3).join('；');
      const more = errors.length > 3 ? `等 ${errors.length} 处` : '';
      message.warning(
        errors.length
          ? `部分章节未生成成功：${preview}${more}`
          : '部分章节未生成成功，请检查后重试',
      );
      return;
    }
    setPartialErrors([]);
    const lengthWarn = jobLengthOvershootWarning(job);
    const qualityWarn = jobQualityFlagsWarning(job);
    if (lengthWarn) {
      message.warning(lengthWarn);
    } else if (qualityWarn) {
      message.warning(qualityWarn);
    } else {
      message.success('编写完成');
    }
    if (lengthWarn && qualityWarn) {
      message.info(qualityWarn);
    }
  };

  const waitWriteJobWithPoll = useCallback(
    async (jobId: string, timeoutMs: number): Promise<JobPublic> => {
      const ac = new AbortController();
      waitAbortRef.current = ac;
      currentJobIdRef.current = jobId;
      if (id) rememberJob('write', id, jobId);

      const hydrateMissingBodies = (merged: ReturnType<typeof mergeChapterProgress>) => {
        if (!id || ac.signal.aborted) return;
        const needIds = merged
          .filter(chapterNeedsBodyHydrate)
          .map((c) => c.id)
          .filter((cid) => !bodyHydratePending.has(cid));
        if (needIds.length === 0) return;
        for (const cid of needIds) bodyHydratePending.add(cid);
        void listChapters(id)
          .then((full) => {
            if (ac.signal.aborted) return;
            setChapters((prev) => mergeChapterBodies(prev, full.chapters));
            for (const c of full.chapters) {
              if ((c.content_md || '').trim()) bodyHydratePending.delete(c.id);
            }
            // 仍无正文的允许后续轮询重试
            for (const cid of needIds) {
              const row = full.chapters.find((c) => c.id === cid);
              if (!row || !(row.content_md || '').trim()) {
                bodyHydratePending.delete(cid);
              }
            }
          })
          .catch(() => {
            for (const cid of needIds) bodyHydratePending.delete(cid);
          });
      };

      const refreshProgress = () => {
        if (!id || ac.signal.aborted) return;
        void listChapters(id, { summary: true })
          .then((res) => {
            if (ac.signal.aborted) return;
            setChapters((prev) => {
              const merged = mergeChapterProgress(prev, res.chapters);
              hydrateMissingBodies(merged);
              return merged;
            });
          })
          .catch(() => {
            /* 轮询失败忽略 */
          });
      };
      const timer = window.setInterval(refreshProgress, WRITE_PROGRESS_POLL_MS);

      const abortPromise = new Promise<never>((_, reject) => {
        const onAbort = () => {
          reject(new DOMException('Aborted', 'AbortError'));
        };
        if (ac.signal.aborted) onAbort();
        else ac.signal.addEventListener('abort', onAbort, { once: true });
      });

      try {
        try {
          const viaSse = await Promise.race([
            waitJobTerminalViaSse(jobId, {
              timeoutMs,
              onUpdate: () => refreshProgress(),
            }),
            abortPromise,
          ]);
          if (
            viaSse.status === 'succeeded' ||
            viaSse.status === 'failed' ||
            viaSse.status === 'cancelled'
          ) {
            return viaSse;
          }
        } catch (e) {
          if (isAbortError(e)) throw e;
          /* SSE 不可用时回退轮询 */
        }
        if (ac.signal.aborted) {
          throw new DOMException('Aborted', 'AbortError');
        }
        const intervalMs = WRITE_PROGRESS_POLL_MS;
        const started = Date.now();
        for (;;) {
          if (ac.signal.aborted) {
            throw new DOMException('Aborted', 'AbortError');
          }
          const job = await getJob(jobId);
          if (!ac.signal.aborted) refreshProgress();
          if (
            job.status === 'succeeded' ||
            job.status === 'failed' ||
            job.status === 'cancelled'
          ) {
            return job;
          }
          if (Date.now() - started > timeoutMs) {
            throw new ApiError('任务超时，请稍后重试或改用手动编辑保存', 40810, 408);
          }
          await Promise.race([
            new Promise<void>((r) => window.setTimeout(r, intervalMs)),
            abortPromise,
          ]);
        }
      } finally {
        window.clearInterval(timer);
        if (waitAbortRef.current === ac) waitAbortRef.current = null;
        // 仅当本轮仍是当前 Job 时清理，避免终止后「继续生成」被旧 wait 清掉会话
        if (currentJobIdRef.current === jobId) {
          currentJobIdRef.current = null;
          if (id) clearJob('write', id);
        }
      }
    },
    [id, setChapters, bodyHydratePending],
  );

  // 进页恢复：session 或服务端活跃 write/rewrite Job
  useEffect(() => {
    if (!id || recoveringRef.current) return;
    let cancelled = false;
    void (async () => {
      const job = await resolveWriteActiveJob(id);
      if (!job || cancelled) return;
      recoveringRef.current = true;
      const epoch = ++writeEpochRef.current;
      setWriting(true);
      try {
        const done = await waitWriteJobWithPoll(job.id, WRITE_JOB_TIMEOUT_MS);
        if (cancelled) return;
        reportWriteJobResult(done);
        await load();
      } catch (e) {
        if (!cancelled && !isAbortError(e)) {
          message.error(e instanceof ApiError ? e.message : '恢复编写任务失败');
        }
      } finally {
        if (!cancelled && writeEpochRef.current === epoch) setWriting(false);
        recoveringRef.current = false;
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 进页一次性挂接
  }, [id]);

  const stopWaiting = () => {
    const jobId = currentJobIdRef.current;
    // 作废进行中的 wait / runWriteJob.finally，避免随后「继续生成」被旧回调清掉 writing
    writeEpochRef.current += 1;
    waitAbortRef.current?.abort();
    setWriting(false);
    if (!jobId) {
      message.info('已停止等待生成结果');
      return;
    }
    setStopping(true);
    void (async () => {
      let terminal: 'cancelled' | 'failed' | 'succeeded' | null = null;
      try {
        await cancelJob(jobId);
        const deadline = Date.now() + 90_000;
        while (Date.now() < deadline) {
          const job = await getJob(jobId);
          if (
            job.status === 'cancelled' ||
            job.status === 'failed' ||
            job.status === 'succeeded'
          ) {
            terminal = job.status;
            break;
          }
          await new Promise<void>((r) => window.setTimeout(r, 500));
        }
      } catch {
        /* 取消/轮询失败不阻断解锁 */
      } finally {
        if (id) clearJob('write', id);
        if (currentJobIdRef.current === jobId) currentJobIdRef.current = null;
        setStopping(false);
        if (id) {
          void listChapters(id)
            .then((res) => setChapters(res.chapters))
            .catch(() => undefined);
        }
        if (terminal === 'cancelled') {
          message.info('已终止生成，可继续生成未完成章节');
        } else if (terminal === 'succeeded') {
          message.info('生成已完成（终止请求到达时任务已结束）');
        } else if (terminal === 'failed') {
          message.warning('生成已结束（失败），可继续生成未完成章节');
        } else {
          message.warning('终止请求已发送，请稍后刷新确认章节状态');
        }
      }
    })();
  };

  const showContinue =
    !writing &&
    !stopping &&
    stats.leafCount > 0 &&
    stats.doneLeafCount > 0 &&
    stats.doneLeafCount < stats.leafCount;
  const showRegenerate =
    !writing && !stopping && stats.leafCount > 0 && stats.doneLeafCount >= stats.leafCount;

  const batchFooterLabel = showRegenerate
    ? '重新生成'
    : showContinue
      ? '继续生成'
      : '批量生成';

  const runWriteJob = async (opts?: { nodeIds?: string[]; force?: boolean }) => {
    if (!id) return;
    if (stopping) {
      message.warning('正在终止上一轮生成，请稍后再试');
      return;
    }
    if (knowledgePolicyBusy || settingsSaving) {
      message.warning('知识策略保存中，请稍后再生成');
      return;
    }
    const epoch = ++writeEpochRef.current;
    setWriting(true);
    setPartialErrors([]);
    try {
      const { job_id } = await writeChapters(id, {
        ...(opts?.nodeIds ? { node_ids: opts.nodeIds } : {}),
        ...(opts?.force ? { force: true } : {}),
        ...(modelRef ? { model_ref: modelRef } : {}),
      });
      const job = await waitWriteJobWithPoll(job_id, WRITE_JOB_TIMEOUT_MS);
      reportWriteJobResult(job);
      await load();
    } catch (e) {
      if (isAbortError(e)) return;
      message.error(e instanceof ApiError ? e.message : '编写失败');
    } finally {
      if (writeEpochRef.current === epoch) setWriting(false);
    }
  };

  const startBatchAll = () => {
    if (showRegenerate) {
      modal.confirm({
        title: '重新生成',
        content: '将覆盖全部已有正文并重新生成，确认继续？',
        okText: '重新生成',
        okButtonProps: { danger: true },
        // 勿 return 长任务 Promise：antd 会一直 loading 到 Job 结束
        onOk: () => {
          void runWriteJob({ force: true });
        },
      });
      return;
    }
    modal.confirm({
      title: showContinue ? '继续生成' : '批量生成',
      content: '将为未完成的正文节点生成内容，已有正文默认跳过。确认开始？',
      onOk: () => {
        void runWriteJob();
      },
    });
  };

  const startBatchBranch = (nodeId: string) => {
    const node = findOutlineNode(tree, nodeId);
    if (!node) return;
    const leafIds = collectLeafIds(node);
    modal.confirm({
      title: '批量生成本枝',
      content: `将生成「${node.title}」下 ${leafIds.length} 个正文节点（已有正文默认跳过）。`,
      onOk: () => {
        void runWriteJob({ nodeIds: leafIds });
      },
    });
  };

  const generateLeaf = async (nodeId: string) => {
    if (!id) return;
    if (stopping) {
      message.warning('正在终止上一轮生成，请稍后再试');
      return;
    }
    if (knowledgePolicyBusy || settingsSaving) {
      message.warning('知识策略保存中，请稍后再生成');
      return;
    }
    const chapter = chapterByNode.get(nodeId);
    if (chapter && isChapterDone(chapter)) {
      const epoch = ++writeEpochRef.current;
      setWriting(true);
      try {
        const { job_id } = await rewriteChapter(id, chapter.id, modelRef ? { model_ref: modelRef } : undefined);
        const job = await waitWriteJobWithPoll(job_id, WRITE_JOB_TIMEOUT_MS);
        if (job.status === 'cancelled') {
          message.info('已取消重写');
        } else if (job.status === 'failed') {
          message.error(job.error || '重写失败');
        } else {
          message.success('本段已重写');
        }
        await load();
      } catch (e) {
        if (isAbortError(e)) return;
        message.error(e instanceof ApiError ? e.message : '生成本段失败');
      } finally {
        if (writeEpochRef.current === epoch) setWriting(false);
      }
      return;
    }
    await runWriteJob({ nodeIds: [nodeId] });
  };

  return {
    writing,
    setWriting,
    stopping,
    partialErrors,
    setPartialErrors,
    modelRef,
    setModelRef,
    providers,
    batchFooterLabel,
    waitWriteJobWithPoll,
    runWriteJob,
    stopWaiting,
    startBatchAll,
    startBatchBranch,
    generateLeaf,
  };
}

export type WriteJob = ReturnType<typeof useWriteJob>;
