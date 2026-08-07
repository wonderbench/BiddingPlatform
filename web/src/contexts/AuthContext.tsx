import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { fetchMe, type UserPublic } from '../api/client';

export type UserRole = 'admin' | 'viewer' | 'worker';

type AuthContextValue = {
  user: UserPublic | null;
  loading: boolean;
  refreshMe: () => Promise<UserPublic>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserPublic | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshMe = useCallback(async () => {
    const me = await fetchMe();
    setUser(me);
    return me;
  }, []);

  useEffect(() => {
    let cancelled = false;
    void refreshMe()
      .catch(() => {
        if (!cancelled) setUser(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [refreshMe]);

  const value = useMemo(
    () => ({ user, loading, refreshMe }),
    [user, loading, refreshMe],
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
