/** API：admin 域（由 client.ts 桶文件统一再导出）。 */

import type {
  CostBreakdownItem as CostBreakdownItemGenerated,
  CostReportData as CostReportDataGenerated,
  ModelPriceItem as ModelPriceItemGenerated,
  ProjectCostItem as ProjectCostItemGenerated,
} from './generated/models';
import { apiRequest } from './request';

export type AdminUserItem = {
  id: string;
  username: string;
  role: string;
  nickname: string | null;
  is_active: boolean;
  must_change_password: boolean;
  last_login_at?: string | null;
  token_version?: number;
};

export type UsageAggregateItem = {
  user_id: string | null;
  username: string | null;
  job_count: number;
  llm_calls: number;
  total_tokens: number;
  est_cost_cny?: number;
  avg_ttft_ms?: number | null;
  last_active_at: string | null;
};

export type UsageAggregateResponse = {
  items: UsageAggregateItem[];
};

export type ActivityLogItem = {
  id: string;
  actor_user_id: string | null;
  actor_username: string | null;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  project_id: string | null;
  summary: string;
  ip: string | null;
  created_at: string;
};

export type ActivityLogListResponse = {
  items: ActivityLogItem[];
  total: number;
  page: number;
  page_size: number;
};

export type JobSummaryItem = {
  user_id: string | null;
  status: string;
  type: string;
  count: number;
};

export type JobSummaryResponse = {
  items: JobSummaryItem[];
  worker_heartbeat?: {
    worker_id?: string;
    at?: string;
  } | null;
};

export type AdminJobItem = {
  id: string;
  type: string;
  project_id: string | null;
  user_id: string | null;
  status: string;
  attempts: number;
  error: string | null;
  cancel_requested: boolean;
  lease_owner: string | null;
  lease_until: string | null;
  claim_generation: number;
  queue_age_sec: number | null;
  result?: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
};

export type AdminJobListResponse = {
  items: AdminJobItem[];
  total: number;
  page: number;
  page_size: number;
  worker_heartbeat?: {
    worker_id?: string;
    at?: string;
  } | null;
};

export type WorkSummaryResponse = {
  recent_projects: Array<{
    id: string;
    title: string;
    current_step: string;
    updated_at: string;
  }>;
  active_jobs: Array<{
    id: string;
    type: string;
    status: string;
    project_id: string | null;
    error: string | null;
    updated_at: string;
  }>;
  failed_jobs: Array<{
    id: string;
    type: string;
    status: string;
    project_id: string | null;
    error: string | null;
    updated_at: string;
  }>;
  last_login_at: string | null;
};

export type StorageIntegrityReport = {
  missing_count: number;
  checked_at?: string;
  items?: Array<Record<string, unknown>>;
};

export type CostReportData = CostReportDataGenerated;
export type ProjectCostItem = ProjectCostItemGenerated;
export type CostBreakdownItem = CostBreakdownItemGenerated;
export type ModelPriceItem = ModelPriceItemGenerated;

export function fetchCostReport(params?: { from?: string; to?: string }): Promise<CostReportData> {
  const q = new URLSearchParams();
  if (params?.from) q.set('from', params.from);
  if (params?.to) q.set('to', params.to);
  const suffix = q.toString() ? `?${q.toString()}` : '';
  return apiRequest<CostReportData>(`/admin/cost/report${suffix}`);
}

export function listModelPrices(): Promise<ModelPriceItem[]> {
  return apiRequest<ModelPriceItem[]>('/admin/cost/prices');
}

export function upsertModelPrice(payload: {
  model: string;
  input_per_1m_cny: number;
  output_per_1m_cny: number;
}): Promise<ModelPriceItem[]> {
  return apiRequest<ModelPriceItem[]>('/admin/cost/prices', { method: 'PUT', body: payload });
}

export function deleteModelPrice(model: string): Promise<ModelPriceItem[]> {
  return apiRequest<ModelPriceItem[]>(`/admin/cost/prices?model=${encodeURIComponent(model)}`, {
    method: 'DELETE',
  });
}

export function setProjectBudget(
  projectId: string,
  budgetCny: number | null,
): Promise<{ project_id: string; budget_cny: number | null }> {
  return apiRequest(`/admin/cost/budgets/${projectId}`, {
    method: 'PUT',
    body: { budget_cny: budgetCny },
  });
}

export function listAdminUsers(): Promise<AdminUserItem[]> {
  return apiRequest<AdminUserItem[]>('/admin/users');
}

export function createAdminUser(payload: {
  username: string;
  password: string;
  role: string;
  nickname?: string;
}): Promise<AdminUserItem> {
  return apiRequest<AdminUserItem>('/admin/users', { method: 'POST', body: payload });
}

export function updateAdminUser(
  userId: string,
  payload: {
    is_active?: boolean;
    nickname?: string | null;
    role?: string;
    must_change_password?: boolean;
  },
): Promise<AdminUserItem> {
  return apiRequest<AdminUserItem>(`/admin/users/${userId}`, { method: 'PATCH', body: payload });
}

export function resetAdminUserPassword(
  userId: string,
  password: string,
): Promise<AdminUserItem> {
  return apiRequest<AdminUserItem>(`/admin/users/${userId}/reset-password`, {
    method: 'POST',
    body: { password },
  });
}

export function revokeAdminUserSessions(userId: string): Promise<AdminUserItem> {
  return apiRequest<AdminUserItem>(`/admin/users/${userId}/revoke-sessions`, {
    method: 'POST',
  });
}

export function fetchAdminUsage(params?: {
  user_id?: string;
  from?: string;
  to?: string;
}): Promise<UsageAggregateResponse> {
  const q = new URLSearchParams();
  if (params?.user_id) q.set('user_id', params.user_id);
  if (params?.from) q.set('from', params.from);
  if (params?.to) q.set('to', params.to);
  const suffix = q.toString() ? `?${q.toString()}` : '';
  return apiRequest<UsageAggregateResponse>(`/admin/usage${suffix}`);
}

export function fetchAdminActivities(params?: {
  actor_user_id?: string;
  action?: string;
  project_id?: string;
  from?: string;
  to?: string;
  page?: number;
  page_size?: number;
}): Promise<ActivityLogListResponse> {
  const q = new URLSearchParams();
  if (params?.actor_user_id) q.set('actor_user_id', params.actor_user_id);
  if (params?.action) q.set('action', params.action);
  if (params?.project_id) q.set('project_id', params.project_id);
  if (params?.from) q.set('from', params.from);
  if (params?.to) q.set('to', params.to);
  if (params?.page) q.set('page', String(params.page));
  if (params?.page_size) q.set('page_size', String(params.page_size));
  const suffix = q.toString() ? `?${q.toString()}` : '';
  return apiRequest<ActivityLogListResponse>(`/admin/activities${suffix}`);
}

export function fetchAdminJobsSummary(): Promise<JobSummaryResponse> {
  return apiRequest<JobSummaryResponse>('/admin/jobs/summary');
}

export function listAdminJobs(params?: {
  status?: string;
  type?: string;
  project_id?: string;
  user_id?: string;
  page?: number;
  page_size?: number;
}): Promise<AdminJobListResponse> {
  const q = new URLSearchParams();
  if (params?.status) q.set('status', params.status);
  if (params?.type) q.set('type', params.type);
  if (params?.project_id) q.set('project_id', params.project_id);
  if (params?.user_id) q.set('user_id', params.user_id);
  if (params?.page) q.set('page', String(params.page));
  if (params?.page_size) q.set('page_size', String(params.page_size));
  const suffix = q.toString() ? `?${q.toString()}` : '';
  return apiRequest<AdminJobListResponse>(`/admin/jobs${suffix}`);
}

export function cancelAdminJob(jobId: string): Promise<AdminJobItem> {
  return apiRequest<AdminJobItem>(`/admin/jobs/${jobId}/cancel`, { method: 'POST' });
}

export function retryAdminJob(jobId: string): Promise<AdminJobItem> {
  return apiRequest<AdminJobItem>(`/admin/jobs/${jobId}/retry`, { method: 'POST' });
}

export function fetchStorageIntegrity(): Promise<StorageIntegrityReport> {
  return apiRequest<StorageIntegrityReport>('/admin/storage-integrity');
}

export function fetchWorkSummary(): Promise<WorkSummaryResponse> {
  return apiRequest<WorkSummaryResponse>('/auth/me/work-summary');
}
