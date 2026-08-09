import type { JobPublic } from '../../api/client';
import {
  getJob,
  listProjectActiveJobs,
  waitJobTerminal,
} from '../../api/client';
import {
  clearJob,
  outlinePhaseForJobType,
  pickActiveJob,
  readJob,
  rememberJob,
} from './jobSession';

export type OutlineGenPhase = 'idle' | 'directions' | 'tree' | 'alloc' | 'reconnecting';

export type OutlineAttachHandle = {
  job: JobPublic;
  phase: Exclude<OutlineGenPhase, 'idle' | 'reconnecting'>;
};

/** 目录生成观察超时：仅断连回退用，不清服务端 Job。 */
export const OUTLINE_JOB_WATCH_MS = 15 * 60 * 1000;

/** 解析可恢复的目录相关活跃 Job（session 优先，否则 GET active jobs）。 */
export async function resolveOutlineActiveJob(
  projectId: string,
): Promise<OutlineAttachHandle | null> {
  const stored = readJob('outline', projectId);
  let items: JobPublic[] = [];
  try {
    const res = await listProjectActiveJobs(projectId);
    items = res.items ?? [];
  } catch {
    /* 列表失败时仍尝试用 session id */
  }
  let job = pickActiveJob('outline', items, stored);
  if (!job && stored) {
    try {
      const probed = await getJob(stored);
      if (probed.status === 'pending' || probed.status === 'running') {
        job = probed;
      } else {
        clearJob('outline', projectId);
      }
    } catch {
      clearJob('outline', projectId);
    }
  }
  if (!job) return null;
  const phase = outlinePhaseForJobType(
    job.type,
    (job.result as Record<string, unknown> | null | undefined) ?? null,
  );
  if (!phase) return null;
  rememberJob('outline', projectId, job.id);
  return { job, phase };
}

function isTerminal(status: string): boolean {
  return status === 'succeeded' || status === 'failed' || status === 'cancelled';
}

/** 挂接等待目录 Job；仅终态清除 session。观察超时进入 reconnecting，不清句柄。 */
export async function attachOutlineJob(opts: {
  projectId: string;
  jobId: string;
  onTick?: () => void;
  onUpdate?: (job: JobPublic) => void;
  onReconnect?: () => void;
  tickMs?: number;
  timeoutMs?: number;
}): Promise<JobPublic> {
  rememberJob('outline', opts.projectId, opts.jobId);
  const tickMs = opts.tickMs ?? 300;
  const timeoutMs = opts.timeoutMs ?? OUTLINE_JOB_WATCH_MS;
  const timer =
    opts.onTick != null
      ? window.setInterval(() => {
          opts.onTick?.();
        }, tickMs)
      : null;
  try {
    const job = await waitJobTerminal(opts.jobId, {
      timeoutMs,
      onUpdate: (j) => {
        opts.onUpdate?.(j);
      },
    });
    if (isTerminal(job.status)) {
      clearJob('outline', opts.projectId);
    }
    return job;
  } catch (err) {
    // 观察超时或断流：服务端可能仍在跑，保留恢复句柄
    opts.onReconnect?.();
    try {
      const latest = await getJob(opts.jobId);
      if (isTerminal(latest.status)) {
        clearJob('outline', opts.projectId);
        return latest;
      }
      rememberJob('outline', opts.projectId, opts.jobId);
      throw err;
    } catch (inner) {
      rememberJob('outline', opts.projectId, opts.jobId);
      throw inner instanceof Error ? inner : err;
    }
  } finally {
    if (timer != null) window.clearInterval(timer);
  }
}
