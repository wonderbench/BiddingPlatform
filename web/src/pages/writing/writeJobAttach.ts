import type { JobPublic } from '../../api/client';
import { getJob, listProjectActiveJobs } from '../../api/client';
import { clearJob, pickActiveJob, readJob, rememberJob } from './jobSession';

/** 解析可恢复的正文编写 Job。 */
export async function resolveWriteActiveJob(projectId: string): Promise<JobPublic | null> {
  const stored = readJob('write', projectId);
  let items: JobPublic[] = [];
  try {
    const res = await listProjectActiveJobs(projectId);
    items = res.items ?? [];
  } catch {
    /* ignore */
  }
  let job = pickActiveJob('write', items, stored);
  if (!job && stored) {
    try {
      const probed = await getJob(stored);
      if (probed.status === 'pending' || probed.status === 'running') {
        job = probed;
      } else {
        clearJob('write', projectId);
      }
    } catch {
      clearJob('write', projectId);
    }
  }
  if (job) rememberJob('write', projectId, job.id);
  return job;
}
