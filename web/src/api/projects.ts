/** API：projects 域（由 client.ts 桶文件统一再导出）。 */

import type {
  IntegrationTokenCreatePublic as IntegrationTokenCreatePublicGenerated,
  IntegrationTokenPublic as IntegrationTokenPublicGenerated,
  ProjectPublic as ProjectPublicGenerated,
} from './generated/models';
import { apiRequest } from './request';

export type ProjectPublic = ProjectPublicGenerated;

export type IntegrationTokenPublic = IntegrationTokenPublicGenerated;

export type IntegrationTokenCreatePublic = IntegrationTokenCreatePublicGenerated;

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
  confirmUnknownLot = false,
): Promise<ProjectSnapshotRestoreResult> {
  return apiRequest(`/projects/${projectId}/revision-snapshots/${snapshotId}/restore`, {
    method: 'POST',
    // 旧快照未记录标段时，用户二次确认后带上该标记
    ...(confirmUnknownLot ? { body: { confirm_unknown_lot: true } } : {}),
  });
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
