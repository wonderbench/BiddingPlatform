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
  /** 页面卸载时仍要送达（如释放章节租约） */
  keepalive?: boolean;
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
    keepalive: options.keepalive,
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

export async function apiMultipart<T>(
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

export async function downloadAuthedFile(path: string, filename: string): Promise<void> {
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
