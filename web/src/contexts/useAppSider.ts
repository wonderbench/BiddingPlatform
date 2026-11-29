import { createContext, useContext } from 'react';

export type AppSiderContextValue = {
  collapsed: boolean;
  setCollapsed: (v: boolean | ((prev: boolean) => boolean)) => void;
};

export const AppSiderContext = createContext<AppSiderContextValue | null>(null);

export function useAppSider(): AppSiderContextValue {
  const ctx = useContext(AppSiderContext);
  if (!ctx) {
    throw new Error('useAppSider must be used within AppSiderProvider');
  }
  return ctx;
}
