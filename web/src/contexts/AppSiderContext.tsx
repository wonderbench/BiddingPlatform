import { useMemo, useState, type ReactNode } from 'react';
import { AppSiderContext } from './useAppSider';

export function AppSiderProvider({ children }: { children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);
  const value = useMemo(() => ({ collapsed, setCollapsed }), [collapsed]);
  return <AppSiderContext.Provider value={value}>{children}</AppSiderContext.Provider>;
}
