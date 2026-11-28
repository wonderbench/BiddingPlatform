/** API：settings 域（由 client.ts 桶文件统一再导出）。 */

import { apiRequest } from './request';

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
