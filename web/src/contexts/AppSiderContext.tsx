import { createContext, useContext, useMemo, useState, type ReactNode } from 'react';

type AppSiderContextValue = {
  collapsed: boolean;
  setCollapsed: (v: boolean | ((prev: boolean) => boolean)) => void;
};

const AppSiderContext = createContext<AppSiderContextValue | null>(null);

export function AppSiderProvider({ children }: { children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);
  const value = useMemo(() => ({ collapsed, setCollapsed }), [collapsed]);
  return <AppSiderContext.Provider value={value}>{children}</AppSiderContext.Provider>;
}

export function useAppSider(): AppSiderContextValue {
  const ctx = useContext(AppSiderContext);
  if (!ctx) {
    throw new Error('useAppSider must be used within AppSiderProvider');
  }
  return ctx;
}
