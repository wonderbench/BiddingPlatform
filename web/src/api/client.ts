/** API 客户端：统一 envelope + Bearer。 */

import type {
  AuditFindingPublic as AuditFindingPublicGenerated,
  AuditProjectPublic as AuditProjectPublicGenerated,
  AuditReportPublic as AuditReportPublicGenerated,
  ChapterListPublic as ChapterListPublicGenerated,
  ChapterQcPublic as ChapterQcPublicGenerated,
  ChapterPublic as ChapterPublicGenerated,
  ChapterStatus,
  CostBreakdownItem as CostBreakdownItemGenerated,
  CostReportData as CostReportDataGenerated,
  ModelPriceItem as ModelPriceItemGenerated,
  ProjectCostItem as ProjectCostItemGenerated,
  DiagramProjectDetail as DiagramProjectDetailGenerated,
  DiagramProjectListItem as DiagramProjectListItemGenerated,
  DiagramProjectListPublic as DiagramProjectListPublicGenerated,
  DiagramPublishResult as DiagramPublishResultGenerated,
  DiagramSourceSaveResult as DiagramSourceSaveResultGenerated,
  ExportOptions as ExportOptionsGenerated,
  ExportPreflightPublic as ExportPreflightPublicGenerated,
  ExportPublic as ExportPublicGenerated,
  JobPublic as JobPublicGenerated,
  IntegrationTokenCreatePublic as IntegrationTokenCreatePublicGenerated,
  IntegrationTokenPublic as IntegrationTokenPublicGenerated,
  KnowledgeEvidenceListPublic as KnowledgeEvidenceListPublicGenerated,
  KnowledgeEvidencePublic as KnowledgeEvidencePublicGenerated,
  KnowledgeItemPublic as KnowledgeItemPublicGenerated,
  KnowledgeRetrievalMode as KnowledgeRetrievalModeGenerated,
  OutlineNodePublic as OutlineNodePublicGenerated,
  ProposalImportPublic as ProposalImportPublicGenerated,
  ProposalMappingItem as ProposalMappingItemGenerated,
  ProposalPendingAttachRequest as ProposalPendingAttachRequestGenerated,
  ProposalPendingListPublic as ProposalPendingListPublicGenerated,
  ProposalPreviewPublic as ProposalPreviewPublicGenerated,
  OutlineTreePublic as OutlineTreePublicGenerated,
  ParseResultPublic as ParseResultPublicGenerated,
  ParseMarkdownPublic as ParseMarkdownPublicGenerated,
  PlanPublic as PlanPublicGenerated,
  ProjectPublic as ProjectPublicGenerated,
  ProjectQcPublic as ProjectQcPublicGenerated,
  WritingManifestPublic as WritingManifestPublicGenerated,
  SourceFilePublic as SourceFilePublicGenerated,
  TokenData as TokenDataGenerated,
  TerminologyCheckPublic as TerminologyCheckPublicGenerated,
  TerminologyFindingPublic as TerminologyFindingPublicGenerated,
  UserPublic as UserPublicGenerated,
  GalleryImagePublic as GalleryImagePublicGenerated,
  GalleryPublic as GalleryPublicGenerated,
} from './generated/models';
import type { ExportProfile } from './generated/models/exportProfile';
import type { ExportStartRequest } from './generated/models/exportStartRequest';
import { isJobTerminalStatus } from '../utils/jobStatus';
import {
  ApiError,
  apiRequest,
  clearStoredToken,
  getStoredToken,
  isAuthenticated,
  setStoredToken,
} from './request';
import type { ApiEnvelope } from './request';

export {
  ApiError,
  apiRequest,
  clearStoredToken,
  getStoredToken,
  isAuthenticated,
  setStoredToken,
};
export type { ApiEnvelope, RequestOptions } from './request';

export type UserRole = 'admin' | 'viewer' | 'worker';

export type UserPublic = UserPublicGenerated;
export type TokenData = TokenDataGenerated;
export type ProjectPublic = ProjectPublicGenerated;
export type WritingManifestPublic = WritingManifestPublicGenerated;
export type ParseMarkdownPublic = ParseMarkdownPublicGenerated;
export type TerminologyCheckPublic = TerminologyCheckPublicGenerated;
export type TerminologyFindingPublic = TerminologyFindingPublicGenerated;
export type ChapterQcPublic = ChapterQcPublicGenerated;
export type ProjectQcPublic = ProjectQcPublicGenerated;
export type IntegrationTokenPublic = IntegrationTokenPublicGenerated;
export type IntegrationTokenCreatePublic = IntegrationTokenCreatePublicGenerated;

export function login(payload: { username: string; password: string }): Promise<TokenData> {
  return apiRequest<TokenData>('/auth/login', { method: 'POST', body: payload, auth: false });
}

export function changePassword(payload: {
  old_password: string;
  new_password: string;
}): Promise<{ access_token: string; token_type: string }> {
  return apiRequest<{ access_token: string; token_type: string }>('/auth/me/password', {
    method: 'POST',
    body: payload,
  });
}

export function uploadAvatar(file: File): Promise<UserPublic> {
  const form = new FormData();
  form.append('file', file);
  return apiMultipart<UserPublic>('/auth/me/avatar', form);
}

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

export function updateAuditFinding(
  projectId: string,
  findingId: string,
  payload: { status: 'open' | 'resolved' | 'ignored'; review_note?: string | null },
): Promise<AuditFindingPublic> {
  return apiRequest<AuditFindingPublic>(
    `/audit/projects/${projectId}/findings/${findingId}`,
    { method: 'PATCH', body: payload },
  );
}

export function fetchMe(): Promise<UserPublic> {
  return apiRequest<UserPublic>('/auth/me');
}

export function updateMe(payload: { nickname?: string | null }): Promise<UserPublic> {
  return apiRequest<UserPublic>('/auth/me', { method: 'PATCH', body: payload });
}

export function listProjects(): Promise<ProjectPublic[]> {
  return apiRequest<ProjectPublic[]>('/projects');
}

export function createProject(payload: {
  title: string;
  biz_type?: string;
  biz_subtype?: string | null;
  biz_detail?: string | null;
  appellation?: string;
  knowledge_ids?: string[];
}): Promise<ProjectPublic> {
  return apiRequest<ProjectPublic>('/projects', { method: 'POST', body: payload });
}

export function fetchProject(id: string): Promise<ProjectPublic> {
  return apiRequest<ProjectPublic>(`/projects/${id}`);
}

export function updateProject(
  id: string,
  payload: Partial<{
    title: string;
    biz_type: string;
    biz_subtype: string | null;
    biz_detail: string | null;
    appellation: string | null;
    knowledge_ids: string[];
  }>,
): Promise<ProjectPublic> {
  return apiRequest<ProjectPublic>(`/projects/${id}`, { method: 'PATCH', body: payload });
}

export type ProjectKnowledgeMode = 'auto' | 'selected' | 'none';
export type OutlineNodeKnowledgeMode = 'inherit' | 'selected' | 'none';

export type ProjectKnowledgePolicy = {
  mode: ProjectKnowledgeMode;
  knowledge_ids: string[];
};

export type OutlineNodeKnowledgePolicy = {
  mode: OutlineNodeKnowledgeMode;
  knowledge_ids: string[];
};

export function fetchProjectKnowledgePolicy(projectId: string): Promise<ProjectKnowledgePolicy> {
  return apiRequest<ProjectKnowledgePolicy>(`/projects/${projectId}/knowledge-policy`);
}

export function putProjectKnowledgePolicy(
  projectId: string,
  payload: ProjectKnowledgePolicy,
): Promise<ProjectKnowledgePolicy> {
  return apiRequest<ProjectKnowledgePolicy>(`/projects/${projectId}/knowledge-policy`, {
    method: 'PUT',
    body: payload,
  });
}

export function fetchOutlineNodeKnowledgePolicy(
  projectId: string,
  nodeId: string,
): Promise<OutlineNodeKnowledgePolicy> {
  return apiRequest<OutlineNodeKnowledgePolicy>(
    `/projects/${projectId}/outline/nodes/${nodeId}/knowledge-policy`,
  );
}

export function putOutlineNodeKnowledgePolicy(
  projectId: string,
  nodeId: string,
  payload: OutlineNodeKnowledgePolicy,
): Promise<OutlineNodeKnowledgePolicy> {
  return apiRequest<OutlineNodeKnowledgePolicy>(
    `/projects/${projectId}/outline/nodes/${nodeId}/knowledge-policy`,
    { method: 'PUT', body: payload },
  );
}

export function deleteProject(id: string): Promise<null> {
  return apiRequest<null>(`/projects/${id}`, { method: 'DELETE' });
}

export type ProviderModelPublic = {
  id: string;
  model_id: string;
  display_name: string;
  enabled: boolean;
};

export type ProviderPublic = {
  id: string;
  name: string;
  protocol: string;
  base_url: string;
  api_key_hint: string;
  enabled: boolean;
  models: ProviderModelPublic[];
  created_at: string;
  updated_at: string;
};

export type AiDefaultsPublic = {
  plan_model: string | null;
  write_model: string | null;
  rewrite_model: string | null;
};

export type MineruSettingsPublic = {
  token_hint: string;
  model_version: string;
};

export type ConnectionTestResult = {
  ok: boolean;
  message: string;
  latency_ms: number | null;
};

export function listAiProviders(): Promise<ProviderPublic[]> {
  return apiRequest<ProviderPublic[]>('/settings/providers');
}

export function createAiProvider(payload: {
  name: string;
  protocol: string;
  base_url: string;
  api_key: string;
  enabled?: boolean;
}): Promise<ProviderPublic> {
  return apiRequest<ProviderPublic>('/settings/providers', { method: 'POST', body: payload });
}

export function updateAiProvider(
  id: string,
  payload: Partial<{
    name: string;
    protocol: string;
    base_url: string;
    api_key: string;
    enabled: boolean;
  }>,
): Promise<ProviderPublic> {
  return apiRequest<ProviderPublic>(`/settings/providers/${id}`, { method: 'PATCH', body: payload });
}

export function deleteAiProvider(id: string): Promise<null> {
  return apiRequest<null>(`/settings/providers/${id}`, { method: 'DELETE' });
}

export function testAiProvider(id: string): Promise<ConnectionTestResult> {
  return apiRequest<ConnectionTestResult>(`/settings/providers/${id}/test`, {
    method: 'POST',
    body: {},
  });
}

export function createProviderModel(
  providerId: string,
  payload: { model_id: string; display_name: string; enabled?: boolean },
): Promise<ProviderModelPublic> {
  return apiRequest<ProviderModelPublic>(`/settings/providers/${providerId}/models`, {
    method: 'POST',
    body: payload,
  });
}

export function updateProviderModel(
  providerId: string,
  modelId: string,
  payload: Partial<{ model_id: string; display_name: string; enabled: boolean }>,
): Promise<ProviderModelPublic> {
  return apiRequest<ProviderModelPublic>(
    `/settings/providers/${providerId}/models/${modelId}`,
    { method: 'PATCH', body: payload },
  );
}

export function deleteProviderModel(providerId: string, modelId: string): Promise<null> {
  return apiRequest<null>(`/settings/providers/${providerId}/models/${modelId}`, {
    method: 'DELETE',
  });
}

export function getAiDefaults(): Promise<AiDefaultsPublic> {
  return apiRequest<AiDefaultsPublic>('/settings/defaults');
}

export function putAiDefaults(payload: AiDefaultsPublic): Promise<AiDefaultsPublic> {
  return apiRequest<AiDefaultsPublic>('/settings/defaults', { method: 'PUT', body: payload });
}

export function getMineruSettings(): Promise<MineruSettingsPublic> {
  return apiRequest<MineruSettingsPublic>('/settings/mineru');
}

export function putMineruSettings(payload: {
  token?: string;
  model_version?: string;
}): Promise<MineruSettingsPublic> {
  return apiRequest<MineruSettingsPublic>('/settings/mineru', { method: 'PUT', body: payload });
}

export function testMineruConnection(payload?: { token?: string }): Promise<ConnectionTestResult> {
  return apiRequest<ConnectionTestResult>('/settings/mineru/test', {
    method: 'POST',
    body: payload ?? {},
  });
}

export type SourceFilePublic = SourceFilePublicGenerated;
export type JobPublic = JobPublicGenerated;

export type ParseStartResult = {
  job_id: string;
  job_type: string;
  parse_status: string;
};

export type ParseResultPublic = ParseResultPublicGenerated;

/** 结构化清单行（与 parse.boq_items 对齐；gen:api 后也可走生成类型） */
export type BoqItem = {
  group?: string | null;
  seq?: string | null;
  name?: string | null;
  feature?: string | null;
  unit?: string | null;
  qty?: string | null;
  price?: string | null;
  /** 所属附件锚点，如「附件1」，供多标段过滤 */
  attachment?: string | null;
};

/** 解析识别的标段/分包 */
export type LotOption = {
  id: string;
  name: string;
  brief?: string | null;
  budget?: string | null;
  attachment?: string | null;
  end_date?: string | null;
};

async function apiMultipart<T>(
  path: string,
  form: FormData,
  extraHeaders?: Record<string, string>,
): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  Object.assign(headers, extraHeaders);
  const token = getStoredToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  const response = await fetch(`/api/v1${path}`, {
    method: 'POST',
    headers,
    body: form,
  });

  let envelope: ApiEnvelope<T> | null = null;
  try {
    envelope = (await response.json()) as ApiEnvelope<T>;
  } catch {
    throw new ApiError('响应解析失败', 50000, response.status);
  }
  if (!response.ok || envelope.code !== 0) {
    throw new ApiError(
      envelope.message || '请求失败',
      envelope.code,
      response.status,
      envelope.data,
    );
  }
  return envelope.data;
}

export function listProjectSources(projectId: string): Promise<SourceFilePublic[]> {
  return apiRequest<SourceFilePublic[]>(`/projects/${projectId}/sources`);
}

export function uploadProjectSource(
  projectId: string,
  kind: 'original' | 'md' | 'attach' | 'addendum',
  file: File,
): Promise<SourceFilePublic> {
  const form = new FormData();
  form.append('kind', kind);
  form.append('file', file);
  return apiMultipart<SourceFilePublic>(`/projects/${projectId}/sources`, form);
}

export function startProjectParse(
  projectId: string,
  payload: {
    mode: 'mineru' | 'markdown';
    source_file_id?: string;
    quality_tier?: 'light' | 'quality';
    model_tier?: 'standard' | 'flagship' | 'expert';
  },
): Promise<ParseStartResult> {
  return apiRequest<ParseStartResult>(`/projects/${projectId}/parse`, {
    method: 'POST',
    body: payload,
  });
}

/** 复用已落盘 MD 重抽目录/清单；quality 可额外整理概况 */
export function reExtractParseStructure(
  projectId: string,
  payload?: {
    quality_tier?: 'light' | 'quality';
    model_tier?: 'standard' | 'flagship' | 'expert';
    refresh_scores?: boolean;
  },
): Promise<ParseStartResult> {
  return apiRequest<ParseStartResult>(`/projects/${projectId}/parse-result/re-extract`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function formatExistingToc(
  projectId: string,
  payload: {
    text: string;
    model_tier?: 'standard' | 'flagship' | 'expert';
  },
): Promise<{
  toc: string[];
  markdown: string;
  source: string;
  model_id?: string | null;
  note?: string | null;
}> {
  return apiRequest(`/projects/${projectId}/parse-result/format-existing-toc`, {
    method: 'POST',
    body: payload,
  });
}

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

export type ProjectRollbackTo = 'extract' | 'plan' | 'outline';

export type ProjectRollbackResult = {
  project_id: string;
  from_step: string;
  to_step: string;
  cancelled_jobs: number;
  cleared_chapters: number;
  cleared_outline: boolean;
  cleared_plan: boolean;
  snapshot_id?: string | null;
};

/** 步骤回退：取消流水线 Job 并清理下游数据。 */
export function rollbackProject(
  projectId: string,
  to: ProjectRollbackTo,
): Promise<ProjectRollbackResult> {
  return apiRequest<ProjectRollbackResult>(`/projects/${projectId}/rollback`, {
    method: 'POST',
    body: { to },
  });
}

export type ProjectSnapshotReason = 'rollback' | 'pre_restore' | string;

export type ProjectSnapshot = {
  id: string;
  from_step: string;
  to_step: string;
  reason: ProjectSnapshotReason;
  created_at: string;
  actor_user_id: string | null;
  outline_nodes: number;
  chapters: number;
  chapters_with_content: number;
  has_plan: boolean;
};

export type ProjectSnapshotRestoreResult = {
  project_id: string;
  snapshot_id: string;
  restored_step: string;
  pre_restore_snapshot_id: string;
  cancelled_jobs: number;
  restored_outline_nodes: number;
  restored_chapters: number;
  restored_plan: boolean;
  skipped_refs: number;
};

/** 回退 / 恢复前自动保存的快照（新→旧）。 */
export function listRevisionSnapshots(
  projectId: string,
): Promise<{ items: ProjectSnapshot[]; keep_limit: number }> {
  return apiRequest(`/projects/${projectId}/revision-snapshots`);
}

/** 从快照恢复规划 / 目录 / 正文；恢复前会再保存一份当前状态。 */
export function restoreRevisionSnapshot(
  projectId: string,
  snapshotId: string,
): Promise<ProjectSnapshotRestoreResult> {
  return apiRequest(`/projects/${projectId}/revision-snapshots/${snapshotId}/restore`, {
    method: 'POST',
  });
}

export function getParseResult(projectId: string): Promise<ParseResultPublic> {
  return apiRequest<ParseResultPublic>(`/projects/${projectId}/parse-result`);
}

export function getParseMarkdown(
  projectId: string,
  params?: { cursor?: number; max_chars?: number },
): Promise<ParseMarkdownPublic> {
  const query = new URLSearchParams();
  if (params?.cursor != null) query.set('cursor', String(params.cursor));
  if (params?.max_chars != null) query.set('max_chars', String(params.max_chars));
  const suffix = query.size ? `?${query.toString()}` : '';
  return apiRequest<ParseMarkdownPublic>(`/projects/${projectId}/parse-result/markdown${suffix}`);
}

export function getWritingManifest(projectId: string): Promise<WritingManifestPublic> {
  return apiRequest<WritingManifestPublic>(`/projects/${projectId}/writing-manifest`);
}

export function listIntegrationTokens(projectId: string): Promise<IntegrationTokenPublic[]> {
  return apiRequest<IntegrationTokenPublic[]>(`/projects/${projectId}/integration-tokens`);
}

export function createIntegrationToken(
  projectId: string,
  payload: { name: string; scopes: string[]; expires_in_days?: number },
): Promise<IntegrationTokenCreatePublic> {
  return apiRequest<IntegrationTokenCreatePublic>(`/projects/${projectId}/integration-tokens`, {
    method: 'POST',
    body: payload,
  });
}

export function revokeIntegrationToken(projectId: string, tokenId: string): Promise<null> {
  return apiRequest<null>(`/projects/${projectId}/integration-tokens/${tokenId}`, {
    method: 'DELETE',
  });
}

export function patchParseResult(
  projectId: string,
  payload: {
    overview?: Record<string, unknown> | string;
    scores?: unknown;
    veto?: unknown;
    quality?: Record<string, unknown>;
    boq?: string | null;
    boq_items?: BoqItem[] | null;
    markdown_text?: string;
    expected_revision: number;
    relock_lot?: boolean;
  },
): Promise<ParseResultPublic> {
  return apiRequest<ParseResultPublic>(`/projects/${projectId}/parse-result`, {
    method: 'PATCH',
    body: payload,
  });
}

export function confirmParseResult(
  projectId: string,
  payload?: { acknowledge_empty_scores?: boolean; acknowledge_low_confidence?: boolean },
): Promise<ParseResultPublic> {
  return apiRequest<ParseResultPublic>(`/projects/${projectId}/parse-result/confirm`, {
    method: 'POST',
    body: payload ?? {},
  });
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

export type PlanPublic = PlanPublicGenerated & {
  /** 乐观锁版本；保存时可带 expected_revision */
  revision?: number;
  generating?: boolean;
  truncated?: boolean;
  catalog_style?: string | null;
  catalog_level?: number | null;
  chapter_depths?: Record<string, number> | null;
  catalog_chapters?: string[] | null;
  char_limit?: number;
  word_length_mode?: 'fixed' | 'smart' | string | null;
  segment_word_count?: number | null;
  /** 生成失败标记 */
  failed?: boolean;
  /** 生成失败原因（如 finish_reason=length） */
  fail_reason?: string | null;
  /** 截断未发布草稿已回填到 content_md 供检查 */
  unpublished_draft?: boolean;
  /** 生成中/未发布草稿预览（非正式稿） */
  draft_preview?: string | null;
  draft_content_hash?: string | null;
  draft_revision?: number | null;
};
export type OutlineNodePublic = OutlineNodePublicGenerated;
export type OutlineTreePublic = OutlineTreePublicGenerated;

export function generatePlan(
  projectId: string,
  payload?: { model_ref?: string },
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/plan/generate`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function getPlan(projectId: string): Promise<PlanPublic> {
  return apiRequest<PlanPublic>(`/projects/${projectId}/plan`);
}

export function savePlan(
  projectId: string,
  payload: {
    content_md: string;
    confirmed?: boolean;
    /** 当前 revision，避免覆盖并发写 */
    expected_revision: number;
    /** 失败草稿并发版本 */
    expected_draft_revision?: number;
    catalog_style?: string;
    catalog_level?: number;
    chapter_depths?: Record<string, number>;
    catalog_chapters?: string[];
  },
): Promise<PlanPublic> {
  return apiRequest<PlanPublic>(`/projects/${projectId}/plan`, {
    method: 'PUT',
    body: payload,
  });
}

export function confirmPlan(
  projectId: string,
  payload?: { acknowledge_plan_override?: boolean },
): Promise<PlanPublic> {
  return apiRequest<PlanPublic>(`/projects/${projectId}/plan/confirm`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function generateOutline(
  projectId: string,
  payload?: { model_ref?: string },
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/outline/generate`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function generateOutlinePipeline(
  projectId: string,
  payload?: { model_ref?: string; include_alloc?: boolean },
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/outline/pipeline`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export type OutlineAiExpandPayload = {
  mode: 'add_child' | 'add_sibling';
  node_id: string;
  user_require?: string;
  catalog_style?: string | null;
  max_depth?: number;
  count?: number;
  model_ref?: string;
};

export type OutlineAiOptimizePayload = {
  node_id: string;
  user_require: string;
  catalog_style?: string | null;
  model_ref?: string;
};

export type OutlineAiDiffPayload = {
  node_id?: string | null;
  user_require?: string;
  catalog_style?: string | null;
  start_level?: number | null;
  model_ref?: string;
};

export type OutlineAiPreviewNode = {
  title: string;
  level: number;
  children?: OutlineAiPreviewNode[];
  sort?: number;
};

export type OutlineAiJobResult = {
  action: 'add_child' | 'add_sibling' | 'optimize' | 'diff';
  node_id?: string | null;
  nodes?: OutlineAiPreviewNode[];
};

export function outlineAiExpand(
  projectId: string,
  payload: OutlineAiExpandPayload,
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/outline/ai/expand`, {
    method: 'POST',
    body: payload,
  });
}

export function outlineAiOptimize(
  projectId: string,
  payload: OutlineAiOptimizePayload,
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/outline/ai/optimize`, {
    method: 'POST',
    body: payload,
  });
}

export function outlineAiDiff(
  projectId: string,
  payload: OutlineAiDiffPayload,
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/outline/ai/diff`, {
    method: 'POST',
    body: payload,
  });
}

export type OutlineDirectionPublic = {
  id: string;
  sort: number;
  title: string;
  content_md: string;
  catalog_style?: string | null;
  catalog_level?: number | null;
  extra_require?: string | null;
  preview_json?: string | null;
};

export type OutlineDirectionUpdatePayload = {
  title?: string;
  content_md?: string;
  sort?: number;
  catalog_style?: string;
  catalog_level?: number;
  extra_require?: string;
};

export type OutlineDirectionPreviewPayload = {
  catalog_style?: string;
  catalog_level?: number;
  extra_require?: string;
  model_ref?: string;
};

export type OutlineDirectionApplyPreviewResponse = {
  direction: OutlineDirectionPublic;
  outline: OutlineTreePublic;
};

export type OutlineDirectionListPublic = {
  project_id: string;
  items: OutlineDirectionPublic[];
};

export function listOutlineDirections(
  projectId: string,
): Promise<OutlineDirectionListPublic> {
  return apiRequest<OutlineDirectionListPublic>(`/projects/${projectId}/outline/directions`);
}

export function generateOutlineDirections(
  projectId: string,
  payload?: { model_ref?: string },
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/outline/directions/generate`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function updateOutlineDirection(
  projectId: string,
  directionId: string,
  payload: OutlineDirectionUpdatePayload,
): Promise<OutlineDirectionPublic> {
  return apiRequest<OutlineDirectionPublic>(
    `/projects/${projectId}/outline/directions/${directionId}`,
    { method: 'PUT', body: payload },
  );
}

export function deleteOutlineDirection(
  projectId: string,
  directionId: string,
): Promise<OutlineDirectionListPublic> {
  return apiRequest<OutlineDirectionListPublic>(
    `/projects/${projectId}/outline/directions/${directionId}`,
    { method: 'DELETE' },
  );
}

export function regenerateOutlineDirection(
  projectId: string,
  directionId: string,
  payload?: { model_ref?: string },
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(
    `/projects/${projectId}/outline/directions/${directionId}/regenerate`,
    { method: 'POST', body: payload ?? {} },
  );
}

export function previewOutlineDirectionChapter(
  projectId: string,
  directionId: string,
  payload?: OutlineDirectionPreviewPayload,
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(
    `/projects/${projectId}/outline/directions/${directionId}/preview`,
    { method: 'POST', body: payload ?? {} },
  );
}

export function applyOutlineDirectionPreview(
  projectId: string,
  directionId: string,
  payload: OutlineDirectionUpdatePayload,
): Promise<OutlineDirectionApplyPreviewResponse> {
  return apiRequest<OutlineDirectionApplyPreviewResponse>(
    `/projects/${projectId}/outline/directions/${directionId}/apply-preview`,
    { method: 'POST', body: payload },
  );
}

export function getOutline(projectId: string): Promise<OutlineTreePublic> {
  return apiRequest<OutlineTreePublic>(`/projects/${projectId}/outline`);
}

export function saveOutline(
  projectId: string,
  payload: {
    nodes: Array<{
      id?: string;
      parent_id?: string | null;
      title: string;
      level: number;
      target_words?: number;
      sort?: number;
      score_refs?: string[] | null;
      word_length_basis?: string | null;
      write_meta?: Record<string, unknown> | null;
    }>;
    expected_revision: number;
  },
): Promise<OutlineTreePublic> {
  return apiRequest<OutlineTreePublic>(`/projects/${projectId}/outline`, {
    method: 'PUT',
    body: payload,
  });
}

export type OutlineConfirmResult = {
  project_id: string;
  confirmed: boolean;
  job_id?: string | null;
  nodes?: OutlineNodePublic[] | null;
};

export function confirmOutline(
  projectId: string,
  payload?: {
    word_length_mode?: 'fixed' | 'smart';
    segment_word_count?: number | null;
  },
): Promise<OutlineConfirmResult> {
  return apiRequest<OutlineConfirmResult>(`/projects/${projectId}/outline/confirm`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function flattenOutlineNodes(
  nodes: OutlineNodePublic[],
  parentId: string | null = null,
): Array<{
  id: string;
  parent_id: string | null;
  title: string;
  level: number;
  target_words: number;
  sort: number;
  score_refs?: string[] | null;
  word_length_basis?: string | null;
  write_meta?: Record<string, unknown> | null;
}> {
  const out: Array<{
    id: string;
    parent_id: string | null;
    title: string;
    level: number;
    target_words: number;
    sort: number;
    score_refs?: string[] | null;
    word_length_basis?: string | null;
    write_meta?: Record<string, unknown> | null;
  }> = [];
  nodes.forEach((node, idx) => {
    out.push({
      id: node.id,
      parent_id: parentId,
      title: node.title,
      level: node.level,
      target_words: node.target_words,
      sort: node.sort ?? idx,
      // 保留 AI/手填评分映射，避免目录页保存时被静默清空
      score_refs: node.score_refs ?? null,
      word_length_basis: node.word_length_basis ?? null,
      write_meta: node.write_meta ?? null,
    });
    if (node.children?.length) {
      out.push(...flattenOutlineNodes(node.children, node.id));
    }
  });
  return out;
}

export type ChapterPublic = ChapterPublicGenerated;
export type ChapterListPublic = ChapterListPublicGenerated;

export type ProjectFactCandidate = {
  id: string;
  candidate_value: string;
  source_kind: string;
  source_label: string;
  source_file_id: string | null;
  source_file_name: string | null;
  source_anchor: string | null;
  created_at?: string | null;
};

export type ProjectFactPublic = {
  id: string;
  project_id: string;
  fact_key: string;
  fact_value: string;
  source_anchor: string | null;
  status: string;
  scope: string;
  revision: number;
  source_file_id: string | null;
  updated_at?: string | null;
  candidates?: ProjectFactCandidate[];
};

export function listProjectFacts(projectId: string): Promise<{ items: ProjectFactPublic[] }> {
  return apiRequest<{ items: ProjectFactPublic[] }>(`/projects/${projectId}/facts`);
}

export function patchProjectFact(
  projectId: string,
  factId: string,
  payload: { fact_value?: string; status?: string; source_anchor?: string },
): Promise<ProjectFactPublic> {
  return apiRequest<ProjectFactPublic>(`/projects/${projectId}/facts/${factId}`, {
    method: 'PATCH',
    body: payload,
  });
}

/** 裁决事实冲突：candidate_id / keep_current / custom_value 三选一。 */
export function resolveProjectFact(
  projectId: string,
  factId: string,
  payload: { candidate_id: string } | { keep_current: true } | { custom_value: string },
): Promise<ProjectFactPublic> {
  return apiRequest<ProjectFactPublic>(`/projects/${projectId}/facts/${factId}/resolve`, {
    method: 'POST',
    body: payload,
  });
}

export type ChapterStaleRewriteResult = {
  job_ids: string[];
  chapter_ids: string[];
  skipped: string[];
};

/** 为所有因项目事实变更而过期（content_stale）的章节各入队一次重写。 */
export function rewriteStaleChapters(projectId: string): Promise<ChapterStaleRewriteResult> {
  return apiRequest<ChapterStaleRewriteResult>(`/projects/${projectId}/chapters/rewrite-stale`, {
    method: 'POST',
  });
}

export type ProposalImportResult = ProposalImportPublicGenerated;
export type ProposalMappingItem = ProposalMappingItemGenerated;
export type ProposalPreview = ProposalPreviewPublicGenerated;
export type ProposalPendingList = ProposalPendingListPublicGenerated;
export type ProposalPendingAttachPayload = ProposalPendingAttachRequestGenerated;

export function previewProposalMapping(
  projectId: string,
  contentMd: string,
): Promise<ProposalPreview> {
  return apiRequest<ProposalPreview>(`/projects/${projectId}/chapters/import-proposal/preview`, {
    method: 'POST',
    body: { content_md: contentMd },
  });
}

export function importProposalMarkdown(
  projectId: string,
  contentMd: string,
  items: ProposalMappingItem[],
): Promise<ProposalImportResult> {
  return apiRequest<ProposalImportResult>(`/projects/${projectId}/chapters/import-proposal`, {
    method: 'POST',
    body: { content_md: contentMd, items },
  });
}

export function listProposalPending(projectId: string): Promise<ProposalPendingList> {
  return apiRequest<ProposalPendingList>(`/projects/${projectId}/proposal-pending`);
}

export function attachProposalPending(
  projectId: string,
  pendingId: string,
  payload: ProposalPendingAttachPayload,
): Promise<ProposalImportResult> {
  return apiRequest<ProposalImportResult>(
    `/projects/${projectId}/proposal-pending/${pendingId}/attach`,
    { method: 'POST', body: payload },
  );
}

export function discardProposalPending(projectId: string, pendingId: string): Promise<null> {
  return apiRequest<null>(`/projects/${projectId}/proposal-pending/${pendingId}`, {
    method: 'DELETE',
  });
}

export function runChapterQc(
  projectId: string,
  chapterId: string,
): Promise<ChapterQcPublic> {
  return apiRequest<ChapterQcPublic>(`/projects/${projectId}/chapters/${chapterId}/qc`, {
    method: 'POST',
  });
}

export function runProjectQc(projectId: string): Promise<ProjectQcPublic> {
  return apiRequest<ProjectQcPublic>(`/projects/${projectId}/chapters/qc`, { method: 'POST' });
}

export function listChapters(
  projectId: string,
  opts?: { summary?: boolean },
): Promise<ChapterListPublic> {
  const q = opts?.summary ? '?summary=true' : '';
  return apiRequest<ChapterListPublic>(`/projects/${projectId}/chapters${q}`);
}

export type KnowledgeRetrievalMode = KnowledgeRetrievalModeGenerated;
export type KnowledgeEvidencePublic = KnowledgeEvidencePublicGenerated;
export type KnowledgeEvidenceListPublic = KnowledgeEvidenceListPublicGenerated;

export function listChapterKnowledgeEvidence(
  projectId: string,
  chapterId: string,
): Promise<KnowledgeEvidenceListPublic> {
  return apiRequest<KnowledgeEvidenceListPublic>(
    `/projects/${projectId}/chapters/${chapterId}/knowledge-evidence`,
  );
}

export function patchChapter(
  projectId: string,
  chapterId: string,
  payload: { content_md?: string; status?: ChapterStatus; expected_version: number },
): Promise<ChapterPublic> {
  return apiRequest<ChapterPublic>(`/projects/${projectId}/chapters/${chapterId}`, {
    method: 'PATCH',
    body: payload,
  });
}

export function getChapter(projectId: string, chapterId: string): Promise<ChapterPublic> {
  return apiRequest<ChapterPublic>(`/projects/${projectId}/chapters/${chapterId}`);
}

export function checkChapterTerminology(
  projectId: string,
  payload?: { chapter_id?: string },
): Promise<TerminologyCheckPublic> {
  return apiRequest<TerminologyCheckPublic>(`/projects/${projectId}/chapters/terminology-check`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function writeChapters(
  projectId: string,
  payload?: { node_ids?: string[]; force?: boolean; model_ref?: string },
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/chapters/write`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function rewriteChapter(
  projectId: string,
  chapterId: string,
  payload?: { model_ref?: string; requirements?: string },
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/chapters/${chapterId}/rewrite`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function confirmWrite(projectId: string): Promise<ChapterListPublic> {
  return apiRequest<ChapterListPublic>(`/projects/${projectId}/write/confirm`, {
    method: 'POST',
    body: {},
  });
}

export type WriteAssistField = 'direction' | 'require';

export function writeAssist(
  projectId: string,
  payload: { outline_node_id: string; field: WriteAssistField; hint?: string },
): Promise<{ text: string }> {
  return apiRequest<{ text: string }>(`/projects/${projectId}/chapters/write-assist`, {
    method: 'POST',
    body: payload,
  });
}

export type TextTransformAction = 'expand' | 'shrink' | 'rewrite' | 'summarize_table';

export function fetchTextTransform(
  projectId: string,
  payload: {
    outline_node_id: string;
    action: TextTransformAction;
    selected_text: string;
    hint?: string;
  },
): Promise<{ text: string }> {
  return apiRequest<{ text: string }>(`/projects/${projectId}/chapters/text-transform`, {
    method: 'POST',
    body: payload,
  });
}

export function fetchImageKeywords(
  projectId: string,
  payload: { outline_node_id: string; content_excerpt?: string },
): Promise<{ keywords: string[] }> {
  return apiRequest<{ keywords: string[] }>(`/projects/${projectId}/chapters/image-keywords`, {
    method: 'POST',
    body: payload,
  });
}

export type ExportPublic = ExportPublicGenerated;
export type ExportOptions = ExportOptionsGenerated;
export type ExportPreflightPublic = ExportPreflightPublicGenerated;
export type { ExportProfile };

export type ExportStartResult = {
  job_id: string;
  export_id: string;
  export_ids?: string[];
};

export function startProjectExport(
  projectId: string,
  body?: ExportStartRequest,
): Promise<ExportStartResult> {
  return apiRequest<ExportStartResult>(`/projects/${projectId}/export`, {
    method: 'POST',
    body: body ?? {},
  });
}

export function listProjectExports(projectId: string): Promise<{ items: ExportPublic[] }> {
  return apiRequest<{ items: ExportPublic[] }>(`/projects/${projectId}/exports`);
}

export function getExportPreflight(projectId: string): Promise<ExportPreflightPublic> {
  return apiRequest<ExportPreflightPublic>(`/projects/${projectId}/export/preflight`);
}

export function getExportPrefs(projectId: string): Promise<{ options: ExportOptions }> {
  return apiRequest<{ options: ExportOptions }>(`/projects/${projectId}/export/prefs`);
}

export function updateExportPrefs(
  projectId: string,
  options: ExportOptions,
): Promise<{ options: ExportOptions }> {
  return apiRequest<{ options: ExportOptions }>(`/projects/${projectId}/export/prefs`, {
    method: 'PUT',
    body: { options },
  });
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

export function getExport(exportId: string): Promise<ExportPublic> {
  return apiRequest<ExportPublic>(`/exports/${exportId}`);
}

export async function pollExportUntilDone(
  exportId: string,
  options?: { intervalMs?: number; timeoutMs?: number },
): Promise<ExportPublic> {
  const intervalMs = options?.intervalMs ?? 1500;
  const timeoutMs = options?.timeoutMs ?? 120_000;
  const started = Date.now();
  for (;;) {
    const row = await getExport(exportId);
    if (row.status === 'succeeded' || row.status === 'failed') {
      return row;
    }
    if (Date.now() - started > timeoutMs) {
      throw new ApiError('导出超时', 40800, 408);
    }
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}

async function downloadAuthedFile(path: string, filename: string): Promise<void> {
  const token = getStoredToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(`/api/v1${path}`, { headers });
  if (!response.ok) {
    let message = '下载失败';
    try {
      const envelope = (await response.json()) as ApiEnvelope<unknown>;
      message = envelope.message || message;
    } catch {
      /* binary or empty */
    }
    throw new ApiError(message, response.status, response.status);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function downloadExportFile(exportId: string, filename?: string): Promise<void> {
  return downloadAuthedFile(`/exports/${exportId}/download`, filename ?? `export-${exportId}.docx`);
}

export function downloadOutlineFile(projectId: string, format: 'docx' | 'md'): Promise<void> {
  return downloadAuthedFile(
    `/projects/${projectId}/outline/download?format=${format}`,
    `outline-${projectId}.${format}`,
  );
}

export function downloadChapterFile(
  projectId: string,
  chapterId: string,
  format: 'docx' | 'md',
): Promise<void> {
  return downloadAuthedFile(
    `/projects/${projectId}/chapters/${chapterId}/download?format=${format}`,
    `chapter-${chapterId}.${format}`,
  );
}

// OpenAPI 已含 category / status / scope enum
export type KnowledgeItemPublic = KnowledgeItemPublicGenerated;

export type KnowledgeContentPublic = {
  id: string;
  title: string;
  content: string;
  content_type: string;
};

export type KnowledgeFacetCount = { key: string; count: number };

export type KnowledgeFacetsPublic = {
  scopes: KnowledgeFacetCount[];
  categories: KnowledgeFacetCount[];
};

export type ListKnowledgeParams = {
  scope?: 'system' | 'user';
  category?: string;
  status?: KnowledgeItemPublic['status'];
  q?: string;
};

export function listKnowledge(params?: ListKnowledgeParams): Promise<KnowledgeItemPublic[]> {
  const query = new URLSearchParams();
  if (params?.scope) query.set('scope', params.scope);
  if (params?.category) query.set('category', params.category);
  if (params?.status) query.set('status', params.status);
  if (params?.q?.trim()) query.set('q', params.q.trim());
  const qs = query.toString();
  return apiRequest<KnowledgeItemPublic[]>(`/knowledge${qs ? `?${qs}` : ''}`);
}

export function getKnowledgeFacets(): Promise<KnowledgeFacetsPublic> {
  return apiRequest<KnowledgeFacetsPublic>('/knowledge/facets');
}

export function getKnowledgeContent(id: string): Promise<KnowledgeContentPublic> {
  return apiRequest<KnowledgeContentPublic>(`/knowledge/${id}/content`);
}

export function uploadKnowledge(
  file: File,
  category?: string | null,
): Promise<KnowledgeItemPublic> {
  const form = new FormData();
  form.append('file', file);
  if (category) form.append('category', category);
  return apiMultipart<KnowledgeItemPublic>('/knowledge', form);
}

export function reparseKnowledge(id: string): Promise<KnowledgeItemPublic> {
  return apiRequest<KnowledgeItemPublic>(`/knowledge/${id}/reparse`, { method: 'POST' });
}

export function deleteKnowledge(id: string): Promise<null> {
  return apiRequest<null>(`/knowledge/${id}`, { method: 'DELETE' });
}

export function listKnowledgeReferences(
  id: string,
): Promise<{ items: Array<{
  kind: string;
  project_id: string;
  project_title: string;
  node_id?: string | null;
  node_title?: string | null;
}> }> {
  return apiRequest(`/knowledge/${id}/references`);
}

// status 在 OpenAPI 为 string；framework/report_summary 被展成自由 dict，UI 仍读 groups
export type AuditProjectPublic = Omit<
  AuditProjectPublicGenerated,
  'status' | 'framework' | 'report_summary'
> & {
  status: 'draft' | 'parsing' | 'ready_check' | 'checking' | 'done' | 'failed';
  framework: {
    groups?: Array<{ key: string; title: string; count: number; items?: unknown[] }>;
  } | null;
  report_summary: {
    conclusion?: string;
    by_severity?: Record<string, number>;
  } | null;
};

export type AuditFindingPublic = AuditFindingPublicGenerated;
export type AuditReportPublic = AuditReportPublicGenerated;

export function listAuditProjects(): Promise<AuditProjectPublic[]> {
  return apiRequest<AuditProjectPublic[]>('/audit/projects');
}

export function createAuditProject(payload?: { name?: string }): Promise<AuditProjectPublic> {
  return apiRequest<AuditProjectPublic>('/audit/projects', {
    method: 'POST',
    body: payload ?? {},
  });
}

export function createAuditFromWriting(projectId: string): Promise<AuditProjectPublic> {
  return apiRequest<AuditProjectPublic>(`/audit/projects/from-writing/${projectId}`, {
    method: 'POST',
    body: {},
  });
}

export function deleteAuditProject(id: string): Promise<null> {
  return apiRequest<null>(`/audit/projects/${id}`, { method: 'DELETE' });
}

export function getAuditProject(id: string): Promise<AuditProjectPublic> {
  return apiRequest<AuditProjectPublic>(`/audit/projects/${id}`);
}

export function confirmAuditFramework(
  projectId: string,
  framework?: Record<string, unknown>,
): Promise<AuditProjectPublic> {
  return apiRequest<AuditProjectPublic>(`/audit/projects/${projectId}/framework/confirm`, {
    method: 'POST',
    body: framework ? { framework } : {},
  });
}

export function uploadAuditTender(projectId: string, file: File): Promise<AuditProjectPublic> {
  const form = new FormData();
  form.append('file', file);
  return apiMultipart<AuditProjectPublic>(`/audit/projects/${projectId}/tender`, form);
}

export function uploadAuditBid(
  projectId: string,
  file: File,
  checkTypes: Array<'content' | 'seal'>,
): Promise<AuditProjectPublic> {
  const form = new FormData();
  form.append('file', file);
  form.append('check_types', JSON.stringify(checkTypes));
  return apiMultipart<AuditProjectPublic>(`/audit/projects/${projectId}/bid`, form);
}

export function runAuditCheck(projectId: string): Promise<AuditProjectPublic> {
  return apiRequest<AuditProjectPublic>(`/audit/projects/${projectId}/check`, {
    method: 'POST',
    body: {},
  });
}

export function getAuditReport(projectId: string): Promise<AuditReportPublic> {
  return apiRequest<AuditReportPublic>(`/audit/projects/${projectId}/report`);
}

export async function downloadAuditReportDocx(
  projectId: string,
  filename?: string,
): Promise<void> {
  const token = getStoredToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(`/api/v1/audit/projects/${projectId}/report/docx`, { headers });
  if (!response.ok) {
    let message = '下载失败';
    try {
      const envelope = (await response.json()) as ApiEnvelope<unknown>;
      message = envelope.message || message;
    } catch {
      /* binary or empty */
    }
    throw new ApiError(message, response.status, response.status);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename ?? `audit-report-${projectId}.docx`;
  anchor.click();
  URL.revokeObjectURL(url);
}

export type GalleryPublic = GalleryPublicGenerated;
export type GalleryImagePublic = GalleryImagePublicGenerated;
export type DiagramProjectDetail = DiagramProjectDetailGenerated;
export type DiagramProjectListItem = DiagramProjectListItemGenerated;
export type DiagramProjectListPublic = DiagramProjectListPublicGenerated;
export type DiagramSourceSaveResult = DiagramSourceSaveResultGenerated;
export type DiagramPublishResult = DiagramPublishResultGenerated;

export function listGalleries(): Promise<GalleryPublic[]> {
  return apiRequest<GalleryPublic[]>('/images/galleries');
}

export function searchGalleryImages(query?: string, limit = 24): Promise<GalleryImagePublic[]> {
  const params = new URLSearchParams();
  if (query?.trim()) params.set('q', query.trim());
  params.set('limit', String(limit));
  const qs = params.toString();
  return apiRequest<GalleryImagePublic[]>(`/images/search?${qs}`);
}

export function createGallery(payload: { name: string }): Promise<GalleryPublic> {
  return apiRequest<GalleryPublic>('/images/galleries', { method: 'POST', body: payload });
}

export function updateGallery(id: string, payload: { name: string }): Promise<GalleryPublic> {
  return apiRequest<GalleryPublic>(`/images/galleries/${id}`, {
    method: 'PATCH',
    body: payload,
  });
}

export function deleteGallery(id: string): Promise<null> {
  return apiRequest<null>(`/images/galleries/${id}`, { method: 'DELETE' });
}

export function listGalleryImages(
  galleryId: string,
  params?: { q?: string; category?: string },
): Promise<GalleryImagePublic[]> {
  const query = new URLSearchParams();
  if (params?.q?.trim()) query.set('q', params.q.trim());
  if (params?.category?.trim()) query.set('category', params.category.trim());
  const suffix = query.size > 0 ? `?${query.toString()}` : '';
  return apiRequest<GalleryImagePublic[]>(`/images/galleries/${galleryId}/images${suffix}`);
}

export function uploadGalleryImage(galleryId: string, file: File): Promise<GalleryImagePublic> {
  const form = new FormData();
  form.append('file', file);
  return apiMultipart<GalleryImagePublic>(`/images/galleries/${galleryId}/images`, form);
}

export function deleteGalleryImage(imageId: string): Promise<null> {
  return apiRequest<null>(`/images/images/${imageId}`, { method: 'DELETE' });
}

export function listDiagrams(limit = 50, offset = 0): Promise<DiagramProjectListPublic> {
  return apiRequest<DiagramProjectListPublic>(`/images/diagram-projects?limit=${limit}&offset=${offset}`);
}

export function createDiagram(name: string): Promise<DiagramProjectDetail> {
  return apiRequest<DiagramProjectDetail>('/images/diagram-projects', {
    method: 'POST',
    body: { name },
  });
}

export function getDiagram(projectId: string): Promise<DiagramProjectDetail> {
  return apiRequest<DiagramProjectDetail>(`/images/diagram-projects/${projectId}`);
}

export function renameDiagram(projectId: string, name: string): Promise<DiagramProjectListItem> {
  return apiRequest<DiagramProjectListItem>(`/images/diagram-projects/${projectId}`, {
    method: 'PATCH',
    body: { name },
  });
}

export function deleteDiagram(projectId: string): Promise<null> {
  return apiRequest<null>(`/images/diagram-projects/${projectId}`, { method: 'DELETE' });
}

export function saveDiagramSource(
  projectId: string,
  source: string,
  expectedVersion: number,
): Promise<DiagramSourceSaveResult> {
  return apiRequest<DiagramSourceSaveResult>(`/images/diagram-projects/${projectId}/source`, {
    method: 'PUT',
    body: { source, expected_version: expectedVersion },
  });
}

export function publishDiagram(
  projectId: string,
  payload: {
    galleryId: string;
    expectedSourceVersion: number;
    expectedPublishVersion: number;
    expectedContentVersion: number;
    png: Blob;
    idempotencyKey: string;
  },
): Promise<DiagramPublishResult> {
  const form = new FormData();
  form.append('gallery_id', payload.galleryId);
  form.append('expected_source_version', String(payload.expectedSourceVersion));
  form.append('expected_publish_version', String(payload.expectedPublishVersion));
  form.append('expected_content_version', String(payload.expectedContentVersion));
  form.append('file', payload.png, 'diagram.png');
  return apiMultipart<DiagramPublishResult>(`/images/diagram-projects/${projectId}/publish`, form, {
    'Idempotency-Key': payload.idempotencyKey,
  });
}

/** 带 Bearer 拉取受保护文件，返回 blob: URL（调用方负责 revoke）。 */
export async function fetchAuthedBlobUrl(path: string): Promise<string> {
  const token = getStoredToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  const url = path.startsWith('http') || path.startsWith('blob:') ? path : path;
  const response = await fetch(url, { headers });
  if (!response.ok) {
    throw new ApiError('文件加载失败', response.status, response.status);
  }
  const blob = await response.blob();
  return URL.createObjectURL(blob);
}

export type EnterpriseProfilePublic = {
  basic_json: Record<string, unknown>;
  certificates_json: unknown[];
  personnel_json: unknown[];
  performance_json: unknown[];
  finance_json: unknown[];
  updated_at: string | null;
};

export type EnterpriseProfileUpdate = {
  basic_json?: Record<string, unknown>;
  certificates_json?: unknown[];
  personnel_json?: unknown[];
  performance_json?: unknown[];
  finance_json?: unknown[];
};

export function getEnterpriseProfile(): Promise<EnterpriseProfilePublic> {
  return apiRequest<EnterpriseProfilePublic>('/enterprise/profile');
}

export function putEnterpriseProfile(
  payload: EnterpriseProfileUpdate,
): Promise<EnterpriseProfilePublic> {
  return apiRequest<EnterpriseProfilePublic>('/enterprise/profile', {
    method: 'PUT',
    body: payload,
  });
}

export function uploadEnterpriseAsset(
  file: File,
  field = 'logo',
): Promise<{ url: string; path: string }> {
  const form = new FormData();
  form.append('file', file);
  form.append('field', field);
  return apiMultipart<{ url: string; path: string }>('/enterprise/profile/assets', form);
}
