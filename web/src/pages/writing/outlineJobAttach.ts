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

export type OutlineGenPhase = 'idle' | 'directions' | 'tree' | 'alloc';

export type OutlineAttachHandle = {
  job: JobPublic;
  phase: Exclude<OutlineGenPhase, 'idle'>;
};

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

/** 挂接等待目录 Job，期间可轮询刷新；终态后清 session。 */
export async function attachOutlineJob(opts: {
  projectId: string;
  jobId: string;
  onTick?: () => void;
  onUpdate?: (job: JobPublic) => void;
  tickMs?: number;
}): Promise<JobPublic> {
  rememberJob('outline', opts.projectId, opts.jobId);
  const tickMs = opts.tickMs ?? 300;
  const timer =
    opts.onTick != null
      ? window.setInterval(() => {
          opts.onTick?.();
        }, tickMs)
      : null;
  try {
    return await waitJobTerminal(opts.jobId, {
      onUpdate: (job) => {
        opts.onUpdate?.(job);
      },
    });
  } finally {
    if (timer != null) window.clearInterval(timer);
    clearJob('outline', opts.projectId);
  }
}
