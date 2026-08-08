/** Job 终态判定（SSE / 轮询共用）。 */
export function isJobTerminalStatus(status: string | null | undefined): boolean {
  return status === 'succeeded' || status === 'failed' || status === 'cancelled';
}

export function jobOutcomeLabel(job: {
  status: string;
  outcome?: string | null;
  result?: { outcome?: string; errors?: unknown } | null;
  error?: string | null;
}): string {
  const outcome =
    (typeof job.outcome === 'string' ? job.outcome : null) ||
    (job.result && typeof job.result === 'object' && typeof job.result.outcome === 'string'
      ? job.result.outcome
      : null);
  if (outcome === 'succeeded_with_errors') return '部分成功';
  if (job.status === 'cancelled' || outcome === 'cancelled') return '已取消';
  if (job.status === 'succeeded') return '已完成';
  if (job.status === 'failed') return job.error?.trim() || '失败';
  return job.status;
}
