/** API：auth 域（由 client.ts 桶文件统一再导出）。 */

import type {
  TokenData as TokenDataGenerated,
  UserPublic as UserPublicGenerated,
} from './generated/models';
import { apiMultipart, apiRequest } from './request';

export type UserRole = 'admin' | 'viewer' | 'worker';
export type UserPublic = UserPublicGenerated;

export type TokenData = TokenDataGenerated;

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

export function fetchMe(): Promise<UserPublic> {
  return apiRequest<UserPublic>('/auth/me');
}

export function updateMe(payload: { nickname?: string | null }): Promise<UserPublic> {
  return apiRequest<UserPublic>('/auth/me', { method: 'PATCH', body: payload });
}
