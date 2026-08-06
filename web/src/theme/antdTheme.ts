import type { ThemeConfig } from 'antd';
import { theme as antdThemeToken } from 'antd';
import type { ThemeMode } from './ThemeProvider';

const sharedToken = {
  colorPrimary: '#3E7BFA',
  colorLink: '#0063F7',
  colorSuccess: '#06C270',
  colorWarning: '#FF8800',
  colorError: '#FF3B3B',
  borderRadius: 4,
  borderRadiusLG: 8,
  fontFamily:
    '"PingFang SC", "Microsoft YaHei UI", "Helvetica Neue", Arial, sans-serif',
  fontSize: 14,
  controlHeight: 36,
};

export function getAntdTheme(mode: ThemeMode): ThemeConfig {
  const isDark = mode === 'dark';

  return {
    algorithm: isDark ? antdThemeToken.darkAlgorithm : antdThemeToken.defaultAlgorithm,
    token: {
      ...sharedToken,
      colorLink: isDark ? '#6BA1FF' : '#0063F7',
      colorText: isDark ? '#E8EAED' : '#1C1C28',
      colorTextSecondary: isDark ? '#B0B3BD' : '#555770',
      colorTextTertiary: isDark ? '#8B8F9A' : '#606677',
      colorTextQuaternary: isDark ? '#6B6F7A' : '#A9A9AF',
      colorBorder: isDark ? '#3A3D46' : '#DADCE1',
      colorBorderSecondary: isDark ? '#2F323A' : '#DDE6E9',
      colorBgLayout: isDark ? '#12141A' : '#F6F7FB',
      colorBgContainer: isDark ? '#1C1F28' : '#FFFFFF',
      boxShadowSecondary: isDark
        ? '0 16px 24px rgba(0, 0, 0, 0.45)'
        : '0 16px 24px rgba(96, 97, 112, 0.161)',
    },
    components: {
      Layout: {
        headerHeight: 56,
        headerBg: isDark ? '#1C1F28' : '#FFFFFF',
        siderBg: isDark ? '#1C1F28' : '#FFFFFF',
        bodyBg: isDark ? '#12141A' : '#F6F7FB',
      },
      Menu: {
        itemBorderRadius: 4,
        itemHeight: 40,
        itemSelectedColor: isDark ? '#6BA1FF' : '#0063F7',
        itemSelectedBg: isDark ? 'rgba(62, 123, 250, 0.18)' : 'rgba(62, 123, 250, 0.06)',
        itemHoverBg: isDark ? 'rgba(62, 123, 250, 0.12)' : 'rgba(62, 123, 250, 0.04)',
        darkItemBg: '#1C1F28',
        iconSize: 16,
      },
      Button: {
        primaryShadow: isDark
          ? '0 4px 8px rgba(0, 0, 0, 0.35)'
          : '0 4px 8px rgba(96, 97, 112, 0.161)',
        borderRadius: 4,
      },
      Card: {
        borderRadiusLG: 8,
        paddingLG: 24,
      },
      Table: {
        headerBg: isDark ? '#242833' : '#F5F5F5',
        headerColor: isDark ? '#E8EAED' : '#1C1C28',
      },
      Tabs: {
        itemSelectedColor: '#3E7BFA',
        inkBarColor: '#3E7BFA',
      },
    },
  };
}

/** @deprecated use getAntdTheme('light') */
export const antdTheme = getAntdTheme('light');
