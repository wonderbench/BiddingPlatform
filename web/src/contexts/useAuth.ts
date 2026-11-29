import { createContext, useContext } from 'react';
import type { UserPublic } from '../api/client';

export type UserRole = 'admin' | 'viewer' | 'worker';

export type AuthStatus = 'loading' | 'authenticated' | 'unauthenticated' | 'degraded';

export type AuthContextValue = {
  user: UserPublic | null;
  loading: boolean;
  status: AuthStatus;
  authError: string | null;
  refreshMe: () => Promise<UserPublic | null>;
};

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used within AuthProvider');
  }
  return ctx;
}

export function userRoleLabel(role: string): string {
  if (role === 'admin') return '管理员';
  if (role === 'viewer') return '观察员';
  if (role === 'worker') return '工作端';
  return role;
}
