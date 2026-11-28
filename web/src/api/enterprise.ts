/** API：enterprise 域（由 client.ts 桶文件统一再导出）。 */

import { apiMultipart, apiRequest } from './request';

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
