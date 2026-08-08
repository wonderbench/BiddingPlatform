import { Button, Result } from 'antd';
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { ApiError, clearStoredToken, fetchMe, type UserPublic } from '../api/client';

export type UserRole = 'admin' | 'viewer' | 'worker';

export type AuthStatus = 'loading' | 'authenticated' | 'unauthenticated' | 'degraded';

type AuthContextValue = {
  user: UserPublic | null;
  loading: boolean;
  status: AuthStatus;
  authError: string | null;
  refreshMe: () => Promise<UserPublic | null>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

function isUnauthorized(err: unknown): boolean {
  return (
    err instanceof ApiError && (err.status === 401 || err.code === 40100 || err.code === 40103)
  );
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserPublic | null>(null);
  const [status, setStatus] = useState<AuthStatus>('loading');
  const [authError, setAuthError] = useState<string | null>(null);

  const refreshMe = useCallback(async () => {
    try {
      const me = await fetchMe();
      setUser(me);
      setAuthError(null);
      setStatus('authenticated');
      return me;
    } catch (err) {
      if (isUnauthorized(err)) {
        clearStoredToken();
        setUser(null);
        setAuthError(null);
        setStatus('unauthenticated');
        return null;
      }
      // 瞬时网络错误：不清 token，进入可重试降级态
      setAuthError(err instanceof ApiError ? err.message : '网络异常，无法校验登录状态');
      setStatus('degraded');
      return null;
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    setStatus('loading');
    void refreshMe().finally(() => {
      if (cancelled) return;
    });
    return () => {
      cancelled = true;
    };
  }, [refreshMe]);

  const loading = status === 'loading';

  const value = useMemo(
    () => ({ user, loading, status, authError, refreshMe }),
    [user, loading, status, authError, refreshMe],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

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

/** 鉴权降级可重试面板（供路由守卫复用） */
export function AuthDegradedPanel({
  message,
  onRetry,
}: {
  message: string;
  onRetry: () => void;
}) {
  return (
    <Result
      status="warning"
      title="无法确认登录状态"
      subTitle={message}
      extra={
        <Button type="primary" onClick={onRetry}>
          重试
        </Button>
      }
    />
  );
}
