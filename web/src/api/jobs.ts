/** API：jobs 域（由 client.ts 桶文件统一再导出）。 */

import type {
  JobPublic as JobPublicGenerated,
} from './generated/models';
import { isJobTerminalStatus } from '../utils/jobStatus';
import { ApiError, apiRequest, getStoredToken } from './request';

export type JobPublic = JobPublicGenerated;

export function getJob(jobId: string): Promise<JobPublic> {
  return apiRequest<JobPublic>(`/jobs/${jobId}`);
}

/** 协作取消 Job；pending 立即失败，running 在叶子间隙生效（单次 LLM 不可中断）。 */
export function cancelJob(jobId: string): Promise<JobPublic> {
  return apiRequest<JobPublic>(`/jobs/${jobId}/cancel`, { method: 'POST' });
}

/** 项目进行中 Job（pending/running），供刷新恢复挂接。 */
export function listProjectActiveJobs(
  projectId: string,
): Promise<{ items: JobPublic[] }> {
  return apiRequest<{ items: JobPublic[] }>(
    `/projects/${projectId}/jobs?active=true`,
  );
}

export async function pollJobUntilDone(
  jobId: string,
  opts?: {
    intervalMs?: number;
    timeoutMs?: number;
    onUpdate?: (job: JobPublic) => void;
    signal?: AbortSignal;
  },
): Promise<JobPublic> {
  const intervalMs = opts?.intervalMs ?? 400;
  const timeoutMs = opts?.timeoutMs ?? 120_000;
  const started = Date.now();
  for (;;) {
    if (opts?.signal?.aborted) {
      throw new ApiError('已取消等待', 49900, 499);
    }
    const job = await getJob(jobId);
    opts?.onUpdate?.(job);
    if (isJobTerminalStatus(job.status)) {
      return job;
    }
    if (Date.now() - started > timeoutMs) {
      throw new ApiError('任务超时，请稍后重试或改用手动编辑保存', 40810, 408);
    }
    await new Promise((r) => window.setTimeout(r, intervalMs));
  }
}

/**
 * 等待 Job 到达终端状态：优先 SSE 订阅，失败（超时/网络/SSE 不可用）回退轮询。
 * 供目录/方向/正文等「生成类 Job 等待」复用，避免各页复制 SSE→轮询回退逻辑。
 * onUpdate：SSE/轮询中间态（含 partial result / stream_text）回调。
 */
export async function waitJobTerminal(
  jobId: string,
  options?: { timeoutMs?: number; onUpdate?: (job: JobPublic) => void; signal?: AbortSignal },
): Promise<JobPublic> {
  try {
    return await waitJobTerminalViaSse(jobId, options);
  } catch (err) {
    if (options?.signal?.aborted || (err instanceof ApiError && err.code === 49900)) {
      throw err instanceof ApiError ? err : new ApiError('已取消等待', 49900, 499);
    }
    return pollJobUntilDone(jobId, options);
  }
}

/** 通过 Job SSE（fetch + Authorization）等待终端状态；中间态走 onUpdate */
export async function waitJobTerminalViaSse(
  jobId: string,
  options?: { timeoutMs?: number; onUpdate?: (job: JobPublic) => void; signal?: AbortSignal },
): Promise<JobPublic> {
  const timeoutMs = options?.timeoutMs ?? 120_000;
  const token = getStoredToken();
  if (!token) {
    throw new ApiError('未登录', 40100, 401);
  }
  const started = Date.now();
  const response = await fetch(`/api/v1/jobs/${jobId}/events`, {
    headers: { Authorization: `Bearer ${token}`, Accept: 'text/event-stream' },
    signal: options?.signal,
  });
  if (!response.ok || !response.body) {
    throw new ApiError('无法订阅任务进度', 50000, response.status);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let last: JobPublic | null = null;
  while (Date.now() - started < timeoutMs) {
    if (options?.signal?.aborted) {
      await reader.cancel();
      throw new ApiError('已取消等待', 49900, 499);
    }
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split('\n\n');
    buffer = parts.pop() ?? '';
    for (const part of parts) {
      const line = part.split('\n').find((l) => l.startsWith('data:'));
      if (!line) continue;
      const json = line.slice(5).trim();
      last = JSON.parse(json) as JobPublic;
      options?.onUpdate?.(last);
      if (isJobTerminalStatus(last.status)) {
        await reader.cancel();
        return last;
      }
    }
  }
  // 超时或断流：非终态必须抛错，由 waitJobTerminal 回退轮询；禁止把 pending/running 当完成
  if (last && isJobTerminalStatus(last.status)) {
    return last;
  }
  throw new ApiError('任务进度订阅超时或中断，将尝试轮询', 40800, 408);
}
