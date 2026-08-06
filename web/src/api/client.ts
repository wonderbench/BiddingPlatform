/** API 客户端：统一 envelope + Bearer。 */

const TOKEN_KEY = 'bp_auth';

export type ApiEnvelope<T> = {
  code: number;
  message: string;
  data: T;
};

export class ApiError extends Error {
  code: number;
  status: number;

  constructor(message: string, code: number, status: number) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
  }
}

export function getStoredToken(): string | null {
  const raw = localStorage.getItem(TOKEN_KEY);
  if (!raw) return null;
  if (raw === '1') return null;
  try {
    const parsed = JSON.parse(raw) as { token?: string };
    if (parsed?.token) return parsed.token;
  } catch {
    /* plain token string */
  }
  return raw;
}

export function setStoredToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, JSON.stringify({ token }));
}

export function clearStoredToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

export function isAuthenticated(): boolean {
  return Boolean(getStoredToken());
}

type RequestOptions = {
  method?: string;
  body?: unknown;
  auth?: boolean;
};

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = {
    Accept: 'application/json',
  };
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }
  if (options.auth !== false) {
    const token = getStoredToken();
    if (token) headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch(`/api/v1${path}`, {
    method: options.method ?? (options.body !== undefined ? 'POST' : 'GET'),
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });

  let envelope: ApiEnvelope<T> | null = null;
  try {
    envelope = (await response.json()) as ApiEnvelope<T>;
  } catch {
    throw new ApiError('响应解析失败', 50000, response.status);
  }

  if (!response.ok || envelope.code !== 0) {
    throw new ApiError(envelope.message || '请求失败', envelope.code, response.status);
  }
  return envelope.data;
}

export type UserPublic = {
  id: string;
  phone: string;
  nickname: string | null;
  created_at: string;
};

export type TokenData = {
  access_token: string;
  token_type: string;
};

export type ProjectPublic = {
  id: string;
  title: string;
  biz_type: string;
  appellation: string | null;
  current_step: string;
  parse_status: string | null;
  created_at: string;
  updated_at: string;
};

export function register(payload: {
  phone: string;
  password: string;
  nickname?: string;
}): Promise<UserPublic> {
  return apiRequest<UserPublic>('/auth/register', { method: 'POST', body: payload, auth: false });
}

export function login(payload: { phone: string; password: string }): Promise<TokenData> {
  return apiRequest<TokenData>('/auth/login', { method: 'POST', body: payload, auth: false });
}

export function fetchMe(): Promise<UserPublic> {
  return apiRequest<UserPublic>('/auth/me');
}

export function listProjects(): Promise<ProjectPublic[]> {
  return apiRequest<ProjectPublic[]>('/projects');
}

export function createProject(payload: {
  title: string;
  biz_type?: string;
  appellation?: string;
  current_step?: string;
}): Promise<ProjectPublic> {
  return apiRequest<ProjectPublic>('/projects', { method: 'POST', body: payload });
}

export function updateProject(
  id: string,
  payload: Partial<{
    title: string;
    biz_type: string;
    appellation: string | null;
    current_step: string;
    parse_status: string | null;
  }>,
): Promise<ProjectPublic> {
  return apiRequest<ProjectPublic>(`/projects/${id}`, { method: 'PATCH', body: payload });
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
