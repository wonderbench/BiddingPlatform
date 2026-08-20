import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AppShell } from './layouts/AppShell';
import { RequireAuth } from './components/RequireAuth';
import { RequirePasswordChanged } from './components/RequirePasswordChanged';
import { RequireRole } from './components/RequireRole';
import { ViewerHomeScope } from './components/ViewerHomeScope';
import { LoginPage } from './pages/auth/LoginPage';
import { HomeEntry } from './pages/home/HomeEntry';
import { BidsPage } from './pages/bids/BidsPage';
import { WritingEntryPage } from './pages/writing/WritingEntryPage';
import { IntegrationTokensPage } from './pages/writing/IntegrationTokensPage';
import { WritingPlanPage } from './pages/writing/WritingPlanPage';
import { WritingOutlinePage } from './pages/writing/WritingOutlinePage';
import { WritingWritePage } from './pages/writing/WritingWritePage';
import { ExportPage } from './pages/workspace/ExportPage';
import { KnowledgePage } from './pages/knowledge/KnowledgePage';
import { AiSettingsPage } from './pages/settings/AiSettingsPage';
import { AccountPage } from './pages/account/AccountPage';
import { PlaceholderPage } from './pages/common/PlaceholderPage';
import { EnterpriseInfoPage } from './pages/enterprise/EnterpriseInfoPage';
import { ImageLibraryPage } from './pages/images/ImageLibraryPage';
import { BidAuditPage } from './pages/audit/BidAuditPage';
import { TeamCollaborationPage } from './pages/admin/TeamCollaborationPage';

export default function App() {
  return (
    <BrowserRouter>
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
                <Route path="/assets/images" element={<ImageLibraryPage />} />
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
    </BrowserRouter>
  );
}
