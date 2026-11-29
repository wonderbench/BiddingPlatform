import { Button, Result } from 'antd';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { ApiError, clearStoredToken, fetchMe, type UserPublic } from '../api/client';
import { AuthContext, type AuthStatus } from './useAuth';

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
    // status 初值即 'loading'，挂载时无需再置位
    // oxlint-disable-next-line react/set-state-in-effect -- 会话引导需在挂载时拉取 /me 并回写状态，属外部系统同步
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
