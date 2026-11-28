/** API：export 域（由 client.ts 桶文件统一再导出）。 */

import type {
  ExportOptions as ExportOptionsGenerated,
  ExportPreflightPublic as ExportPreflightPublicGenerated,
  ExportPublic as ExportPublicGenerated,
} from './generated/models';
import type { ExportProfile } from './generated/models/exportProfile';
import type { ExportStartRequest } from './generated/models/exportStartRequest';
import { ApiError, apiRequest, downloadAuthedFile } from './request';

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
