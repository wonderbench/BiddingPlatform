/** 统一 envelope + Bearer；页面只经 client.ts 再导出，禁止直接改用 orval fetcher。 */

export type ApiEnvelope<T> = {
  code: number;
  message: string;
  data: T;
};

export class ApiError extends Error {
  code: number;
  status: number;
  data?: unknown;

  constructor(message: string, code: number, status: number, data?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
    this.data = data;
  }
}

const TOKEN_KEY = 'bp_auth';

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

export type RequestOptions = {
  method?: string;
  body?: unknown;
  auth?: boolean;
  signal?: AbortSignal;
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
    signal: options.signal,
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
