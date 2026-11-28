import { Fragment, lazy, Suspense, useState, type ComponentType, type ReactNode } from 'react';
import {
  createBrowserRouter,
  createRoutesFromElements,
  Navigate,
  Outlet,
  Route,
  RouterProvider,
  useParams,
} from 'react-router-dom';
import { Spin } from 'antd';
import { AppShell } from './layouts/AppShell';
import { RequireAuth } from './components/RequireAuth';
import { RequirePasswordChanged } from './components/RequirePasswordChanged';
import { RequireRole } from './components/RequireRole';
import { ViewerHomeScope } from './components/ViewerHomeScope';

function lazyNamed<M extends Record<string, ComponentType>>(
  loader: () => Promise<M>,
  name: keyof M,
) {
  return lazy(() => loader().then((mod) => ({ default: mod[name] })));
}

const LoginPage = lazyNamed(() => import('./pages/auth/LoginPage'), 'LoginPage');
const HomeEntry = lazyNamed(() => import('./pages/home/HomeEntry'), 'HomeEntry');
// 需要 props，不走 lazyNamed（其约束为无 props 组件）
const PlaceholderPage = lazy(() =>
  import('./pages/common/PlaceholderPage').then((mod) => ({ default: mod.PlaceholderPage })),
);
const BidsPage = lazyNamed(() => import('./pages/bids/BidsPage'), 'BidsPage');
const WritingEntryPage = lazyNamed(
  () => import('./pages/writing/WritingEntryPage'),
  'WritingEntryPage',
);
const IntegrationTokensPage = lazyNamed(
  () => import('./pages/writing/IntegrationTokensPage'),
  'IntegrationTokensPage',
);
const WritingPlanPage = lazyNamed(
  () => import('./pages/writing/WritingPlanPage'),
  'WritingPlanPage',
);
const WritingOutlinePage = lazyNamed(
  () => import('./pages/writing/WritingOutlinePage'),
  'WritingOutlinePage',
);
const WritingWritePage = lazyNamed(
  () => import('./pages/writing/WritingWritePage'),
  'WritingWritePage',
);
const ExportPage = lazyNamed(() => import('./pages/workspace/ExportPage'), 'ExportPage');
const KnowledgePage = lazyNamed(() => import('./pages/knowledge/KnowledgePage'), 'KnowledgePage');
const AiSettingsPage = lazyNamed(() => import('./pages/settings/AiSettingsPage'), 'AiSettingsPage');
const AccountPage = lazyNamed(() => import('./pages/account/AccountPage'), 'AccountPage');
const EnterpriseInfoPage = lazyNamed(
  () => import('./pages/enterprise/EnterpriseInfoPage'),
  'EnterpriseInfoPage',
);
const ImageLibraryWorkspace = lazyNamed(
  () => import('./pages/images/ImageLibraryWorkspace'),
  'ImageLibraryWorkspace',
);
const BidAuditPage = lazyNamed(() => import('./pages/audit/BidAuditPage'), 'BidAuditPage');
const TeamCollaborationPage = lazyNamed(
  () => import('./pages/admin/TeamCollaborationPage'),
  'TeamCollaborationPage',
);

function RouteFallback() {
  return (
    <div style={{ display: 'flex', justifyContent: 'center', padding: 48 }}>
      <Spin />
    </div>
  );
}

/** 路由壳：Suspense 包裹懒加载页面（data router 下由根 layout route 承载） */
function RootLayout() {
  return (
    <Suspense fallback={<RouteFallback />}>
      <Outlet />
    </Suspense>
  );
}

/**
 * 项目 id 在两个已有项目间切换（同一路由复用组件实例）时重挂载子树，
 * 避免上一项目的本地状态泄漏到新项目；/bids/new -> /bids/:id（新建完成）不重挂载。
 */
function ResetOnProjectChange({ children }: { children: ReactNode }) {
  const { id } = useParams();
  const [state, setState] = useState({ id, key: 0 });
  if (state.id !== id) {
    setState({ id, key: state.id && id ? state.key + 1 : state.key });
  }
  return <Fragment key={state.key}>{children}</Fragment>;
}

// useBlocker（未保存守卫）要求 data router
const router = createBrowserRouter(
  createRoutesFromElements(
        <Route element={<RootLayout />}>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<Navigate to="/login" replace />} />
          <Route element={<RequireAuth />}>
            <Route element={<AppShell />}>
              <Route element={<ViewerHomeScope />}>
                <Route path="/account" element={<AccountPage />} />
                <Route element={<RequirePasswordChanged />}>
                  <Route path="/" element={<Navigate to="/home" replace />} />
                  <Route path="/home" element={<HomeEntry />} />
                  {/* 旧观察面板入口收敛到首页仪表盘 */}
                  <Route path="/observe" element={<Navigate to="/home" replace />} />
                  <Route path="/bids" element={<BidsPage />} />
                  <Route element={<RequireRole allowed={['admin']} />}>
                    <Route path="/admin/team" element={<TeamCollaborationPage />} />
                    <Route path="/admin/usage" element={<Navigate to="/admin/team" replace />} />
                    <Route path="/admin/activities" element={<Navigate to="/admin/team" replace />} />
                    <Route path="/admin/users" element={<Navigate to="/admin/team" replace />} />
                  </Route>
                  <Route element={<RequireRole allowed={['admin', 'worker']} />}>
                    <Route path="/bids/new" element={<ResetOnProjectChange><WritingEntryPage /></ResetOnProjectChange>} />
                    <Route path="/bids/:id/extract" element={<ResetOnProjectChange><WritingEntryPage /></ResetOnProjectChange>} />
                    <Route path="/bids/:id/plan" element={<WritingPlanPage />} />
                    <Route path="/bids/:id/outline" element={<WritingOutlinePage />} />
                    <Route path="/bids/:id/write" element={<WritingWritePage />} />
                    <Route path="/bids/:id/export" element={<ExportPage />} />
                    <Route path="/bids/:id/integrations" element={<IntegrationTokensPage />} />
                  </Route>
                  <Route path="/assets/knowledge" element={<KnowledgePage />} />
                  <Route path="/assets/images" element={<ImageLibraryWorkspace />} />
                  <Route path="/assets/tenders" element={<PlaceholderPage title="招标讯息" />} />
                  <Route path="/assets/qualifications" element={<EnterpriseInfoPage />} />
                  <Route element={<RequireRole allowed={['admin', 'worker']} />}>
                    <Route path="/audit" element={<BidAuditPage />} />
                  </Route>
                  <Route element={<RequireRole allowed={['admin', 'worker']} />}>
                    <Route path="/settings/ai" element={<AiSettingsPage />} />
                  </Route>
                </Route>
              </Route>
            </Route>
          </Route>
          <Route path="*" element={<Navigate to="/home" replace />} />
        </Route>,
  ),
);

export default function App() {
  return <RouterProvider router={router} />;
}
