import { useEffect, useState } from 'react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { clearStoredToken, fetchMe, isAuthenticated } from '../api/client';
import { AuthProvider } from '../contexts/AuthContext';

export function RequireAuth() {
  const location = useLocation();
  const [ready, setReady] = useState(false);
  const [authed, setAuthed] = useState(isAuthenticated());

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
      } catch {
        clearStoredToken();
        if (!cancelled) setAuthed(false);
      } finally {
        if (!cancelled) setReady(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [location.pathname]);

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
