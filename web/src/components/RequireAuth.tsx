import { useEffect, useState } from 'react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { ApiError, clearStoredToken, fetchMe, isAuthenticated } from '../api/client';
import { AuthProvider } from '../contexts/AuthContext';

export function RequireAuth() {
  const location = useLocation();
  const [ready, setReady] = useState(false);
  const [authed, setAuthed] = useState(isAuthenticated());

  // 仅挂载时校验一次；瞬时网络失败不登出，仅 401 清 token
  useEffect(() => {
    let cancelled = false;
    if (!isAuthenticated()) {
      setAuthed(false);
      setReady(true);
      return;
    }
    (async () => {
      try {
        await fetchMe();
        if (!cancelled) setAuthed(true);
      } catch (err) {
        const unauthorized =
          err instanceof ApiError && (err.status === 401 || err.code === 40100 || err.code === 40103);
        if (unauthorized) {
          clearStoredToken();
          if (!cancelled) setAuthed(false);
        } else if (!cancelled) {
          // 瞬时失败：保留本地 token，允许进入并由后续请求重试
          setAuthed(true);
        }
      } finally {
        if (!cancelled) setReady(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  if (!ready) return null;
  if (!authed) {
    return <Navigate to={`/login?redirect=${encodeURIComponent(location.pathname)}`} replace />;
  }
  return (
    <AuthProvider>
      <Outlet />
    </AuthProvider>
  );
}
