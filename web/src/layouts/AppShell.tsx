import {
  AuditOutlined,
  BookOutlined,
  FileTextOutlined,
  FormOutlined,
  HomeOutlined,
  IdcardOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MoonOutlined,
  NotificationOutlined,
  PictureOutlined,
  SettingOutlined,
  SunOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { Avatar, Dropdown, Layout, Menu, Tooltip, Typography } from 'antd';
import { useEffect, useState } from 'react';
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom';
import logo from '../assets/logo.png';
import { clearStoredToken, fetchMe, type UserPublic } from '../api/client';
import { AiAssistantFab } from '../components/AiAssistantFab';
import { useUserAvatar } from '../hooks/useUserAvatar';
import { useThemeMode } from '../theme/ThemeProvider';

const { Header, Sider, Content } = Layout;

const mainMenuItems = [
  { key: '/home', icon: <HomeOutlined />, label: '首页' },
  { key: '/bids/new', icon: <FormOutlined />, label: '写标中心' },
  { key: '/bids', icon: <FileTextOutlined />, label: '我的标书' },
  { key: '/assets/knowledge', icon: <BookOutlined />, label: '知识库' },
  { key: '/assets/images', icon: <PictureOutlined />, label: '图片库' },
  { key: '/assets/tenders', icon: <NotificationOutlined />, label: '招标讯息' },
  { key: '/assets/qualifications', icon: <IdcardOutlined />, label: '企业信息' },
  { key: '/audit', icon: <AuditOutlined />, label: '标书审核' },
];

const bottomMenuItems = [
  { key: '/settings/ai', icon: <SettingOutlined />, label: '系统设置' },
  { key: '/account', icon: <UserOutlined />, label: '个人中心' },
];

const allMenuKeys = [...mainMenuItems, ...bottomMenuItems].map((m) => m.key);

export function AppShell() {
  const [collapsed, setCollapsed] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const { avatarUrl } = useUserAvatar();
  const { isDark, toggleMode } = useThemeMode();
  const [me, setMe] = useState<UserPublic | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchMe()
      .then((user) => {
        if (!cancelled) {
          setMe(user);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setMe(null);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const displayName = me?.nickname?.trim() || '用户';

  const selected = (() => {
    const path = location.pathname;
    if (
      path === '/bids/new' ||
      /\/bids\/[^/]+\/(extract|plan|outline|write)$/.test(path)
    ) {
      return '/bids/new';
    }
    return (
      allMenuKeys
        .filter((k) => path === k || (k !== '/home' && path.startsWith(k)))
        .sort((a, b) => b.length - a.length)[0] ?? '/home'
    );
  })();

  return (
    <Layout className="app-shell">
      <Header className="app-header">
        <div className="app-header-left">
          <Link to="/home" className="app-logo">
            <img src={logo} alt="路润集团智慧投标管理系统" className="app-logo-img" />
            <span className="app-logo-title">路润集团智慧投标管理系统</span>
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
          <Dropdown
            menu={{
              items: [
                {
                  key: 'account',
                  label: '个人中心',
                  onClick: () => navigate('/account'),
                },
                {
                  key: 'settings',
                  label: '系统设置',
                  onClick: () => navigate('/settings/ai'),
                },
                { type: 'divider' },
                {
                  key: 'logout',
                  label: '退出登录',
                  onClick: () => {
                    clearStoredToken();
                    navigate('/login');
                  },
                },
              ],
            }}
          >
            <button type="button" className="user-trigger">
              <Avatar size={32} src={avatarUrl} />
              <Typography.Text>{displayName}</Typography.Text>
            </button>
          </Dropdown>
        </div>
      </Header>
      <Layout className="app-body">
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
        <Content className="app-content">
          <Outlet />
        </Content>
      </Layout>
      <AiAssistantFab />
    </Layout>
  );
}
