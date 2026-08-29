import { lazy, Suspense, type ComponentType } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { Spin } from 'antd';
import { AppShell } from './layouts/AppShell';
import { RequireAuth } from './components/RequireAuth';
import { RequirePasswordChanged } from './components/RequirePasswordChanged';
import { RequireRole } from './components/RequireRole';
import { ViewerHomeScope } from './components/ViewerHomeScope';
import { LoginPage } from './pages/auth/LoginPage';
import { HomeEntry } from './pages/home/HomeEntry';
import { PlaceholderPage } from './pages/common/PlaceholderPage';

function lazyNamed<M extends Record<string, ComponentType>>(
  loader: () => Promise<M>,
  name: keyof M,
) {
  return lazy(() => loader().then((mod) => ({ default: mod[name] })));
}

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

export default function App() {
  return (
    <BrowserRouter>
      <Suspense fallback={<RouteFallback />}>
        <Routes>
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
                    <Route path="/bids/new" element={<WritingEntryPage />} />
                    <Route path="/bids/:id/extract" element={<WritingEntryPage />} />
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
        </Routes>
      </Suspense>
    </BrowserRouter>
  );
}
