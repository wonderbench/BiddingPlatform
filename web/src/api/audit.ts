/** API：audit 域（由 client.ts 桶文件统一再导出）。 */

import type {
  AuditFindingPublic as AuditFindingPublicGenerated,
  AuditProjectPublic as AuditProjectPublicGenerated,
  AuditReportPublic as AuditReportPublicGenerated,
} from './generated/models';
import { ApiError, apiMultipart, apiRequest, getStoredToken, type ApiEnvelope } from './request';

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
