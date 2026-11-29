import {
  AuditOutlined,
  BookOutlined,
  ClusterOutlined,
  FileTextOutlined,
  FormOutlined,
  HomeOutlined,
  IdcardOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MoonOutlined,
  PictureOutlined,
  SettingOutlined,
  SunOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { Avatar, Dropdown, Layout, Menu, Tooltip, Typography } from 'antd';
import type { MenuProps } from 'antd';
import { useMemo } from 'react';
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom';
import logo from '../assets/logo.png';
import { clearStoredToken } from '../api/client';
import { AiTipBanner } from '../components/AiTipBanner';
import { useUserAvatar } from '../hooks/useUserAvatar';
import { useAuth } from '../contexts/useAuth';
import { AppSiderProvider } from '../contexts/AppSiderContext';
import { useAppSider } from '../contexts/useAppSider';
import { useThemeMode } from '../theme/useThemeMode';
import { P1_NAV_ENABLED } from '../config/capabilities';

const { Header, Sider, Content } = Layout;

type MenuItem = NonNullable<MenuProps['items']>[number];

function AppShellInner() {
  const { collapsed, setCollapsed } = useAppSider();
  const location = useLocation();
  const navigate = useNavigate();
  const { avatarUrl } = useUserAvatar();
  const { user } = useAuth();
  const { isDark, toggleMode } = useThemeMode();

  const role = user?.role;
  const isViewer = role === 'viewer';
  const displayName = user?.nickname?.trim() || user?.username || '用户';

  const mainMenuItems = useMemo(() => {
    // 观察端无侧栏，菜单不组装
    if (role === 'viewer') return [] as MenuItem[];

    const items: MenuItem[] = [
      { key: '/home', icon: <HomeOutlined />, label: '首页' },
    ];
    if (role === 'admin' || role === 'worker') {
      items.push({ key: '/bids/new', icon: <FormOutlined />, label: '写标中心' });
    }
    items.push({ key: '/bids', icon: <FileTextOutlined />, label: '我的标书' });
    if (role === 'admin' || role === 'worker') {
      items.push({ key: '/assets/knowledge', icon: <BookOutlined />, label: '知识库' });
      if (P1_NAV_ENABLED) {
        items.push(
          { key: '/assets/images', icon: <PictureOutlined />, label: '图片库' },
          { key: '/assets/qualifications', icon: <IdcardOutlined />, label: '企业信息' },
          { key: '/audit', icon: <AuditOutlined />, label: '标书审核' },
        );
      }
    }
    return items;
  }, [role]);

  const bottomMenuItems = useMemo(() => {
    if (role === 'viewer') return [] as MenuItem[];

    const items: MenuItem[] = [];

    // 分割线下方、系统设置上方：团队协作（页内横向栏切换子功能）
    if (role === 'admin') {
      items.push({
        key: '/admin/team',
        icon: <ClusterOutlined />,
        label: '团队协作',
      });
    }

    if (role === 'admin' || role === 'worker') {
      items.push({ key: '/settings/ai', icon: <SettingOutlined />, label: '系统设置' });
    }
    items.push({ key: '/account', icon: <UserOutlined />, label: '个人中心' });
    return items;
  }, [role]);

  const allKeys = useMemo(
    () =>
      [...mainMenuItems, ...bottomMenuItems]
        .map((m) => (m && 'key' in m && m.key != null ? String(m.key) : null))
        .filter((k): k is string => Boolean(k)),
    [mainMenuItems, bottomMenuItems],
  );

  const selected = (() => {
    const path = location.pathname;
    if (
      path === '/bids/new' ||
      /\/bids\/[^/]+\/(extract|plan|outline|write)$/.test(path)
    ) {
      return '/bids/new';
    }
    // 旧路径重定向前来时仍高亮团队协作
    if (path.startsWith('/admin/')) {
      return '/admin/team';
    }
    return (
      allKeys
        .filter((k) => path === k || (k !== '/home' && path.startsWith(k)))
        .sort((a, b) => b.length - a.length)[0] ?? '/home'
    );
  })();

  const headerMenuItems = useMemo(() => {
    const items: MenuProps['items'] = [
      {
        key: 'account',
        label: '个人中心',
        onClick: () => navigate('/account'),
      },
    ];
    if (role === 'admin' || role === 'worker') {
      items.push({
        key: 'settings',
        label: '系统设置',
        onClick: () => navigate('/settings/ai'),
      });
    }
    items.push({ type: 'divider' });
    items.push({
      key: 'logout',
      label: '退出登录',
      onClick: () => {
        clearStoredToken();
        navigate('/login');
      },
    });
    return items;
  }, [navigate, role]);

  return (
    <Layout className="app-shell">
      <Header className="app-header">
        <div className="app-header-left">
          <Link to="/home" className="app-logo">
            <img src={logo} alt="路润集团智慧投标管理系统" className="app-logo-img" />
            <span className="app-logo-title">路润集团智慧投标管理系统</span>
            {isViewer ? <span className="app-logo-board">总体数据看板</span> : null}
          </Link>
        </div>
        <div className="app-header-right">
          <Tooltip title={isDark ? '切换浅色模式' : '切换深色模式'}>
            <button
              type="button"
              className="theme-toggle"
              onClick={toggleMode}
              aria-label={isDark ? '切换浅色模式' : '切换深色模式'}
            >
              {isDark ? <SunOutlined /> : <MoonOutlined />}
            </button>
          </Tooltip>
          <Dropdown menu={{ items: headerMenuItems }}>
            <button type="button" className="user-trigger">
              <Avatar size={32} src={avatarUrl} />
              <Typography.Text>{displayName}</Typography.Text>
            </button>
          </Dropdown>
        </div>
      </Header>
      <Layout className="app-body">
        {isViewer ? null : (
          <Sider
            width={220}
            collapsedWidth={64}
            collapsed={collapsed}
            className="app-sider"
            theme={isDark ? 'dark' : 'light'}
          >
            <Menu
              mode="inline"
              theme={isDark ? 'dark' : 'light'}
              selectedKeys={[selected]}
              items={mainMenuItems}
              onClick={({ key }) => navigate(key)}
              className="app-sider-main-menu"
            />
            <div className="app-sider-bottom">
              <Menu
                mode="inline"
                theme={isDark ? 'dark' : 'light'}
                selectedKeys={[selected]}
                items={bottomMenuItems}
                onClick={({ key }) => navigate(key)}
              />
              <div className="sider-collapse-block">
                <button
                  type="button"
                  className="sider-toggle"
                  onClick={() => setCollapsed((v) => !v)}
                  aria-label={collapsed ? '展开侧栏' : '折叠侧栏'}
                >
                  {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
                  {!collapsed ? <span>收起菜单</span> : null}
                </button>
              </div>
            </div>
          </Sider>
        )}
        <Content className="app-content">
          {isViewer ? null : <AiTipBanner />}
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  );
}

export function AppShell() {
  return (
    <AppSiderProvider>
      <AppShellInner />
    </AppSiderProvider>
  );
}
