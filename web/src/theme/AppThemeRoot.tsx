import { ConfigProvider, App as AntApp } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { useMemo, type ReactNode } from 'react';
import { getAntdTheme } from './antdTheme';
import { ThemeProvider } from './ThemeProvider';
import { useThemeMode } from './useThemeMode';

function ThemedApp({ children }: { children: ReactNode }) {
  const { mode } = useThemeMode();
  const theme = useMemo(() => getAntdTheme(mode), [mode]);

  return (
    <ConfigProvider locale={zhCN} theme={theme}>
      <AntApp>{children}</AntApp>
    </ConfigProvider>
  );
}

export function AppThemeRoot({ children }: { children: ReactNode }) {
  return (
    <ThemeProvider>
      <ThemedApp>{children}</ThemedApp>
    </ThemeProvider>
  );
}
