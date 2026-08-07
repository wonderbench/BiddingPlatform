import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AppShell } from './layouts/AppShell';
import { RequireAuth } from './components/RequireAuth';
import { RequirePasswordChanged } from './components/RequirePasswordChanged';
import { RequireRole } from './components/RequireRole';
import { LoginPage } from './pages/auth/LoginPage';
import { HomePage } from './pages/home/HomePage';
import { BidsPage } from './pages/bids/BidsPage';
import { WritingEntryPage } from './pages/writing/WritingEntryPage';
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
import { UsagePage } from './pages/admin/UsagePage';
import { AdminUsersPage } from './pages/admin/AdminUsersPage';
import { ActivitiesPage } from './pages/admin/ActivitiesPage';
import { ObservePage } from './pages/observe/ObservePage';

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<Navigate to="/login" replace />} />
        <Route element={<RequireAuth />}>
          <Route element={<AppShell />}>
            <Route path="/account" element={<AccountPage />} />
            <Route element={<RequirePasswordChanged />}>
              <Route path="/" element={<Navigate to="/home" replace />} />
              <Route path="/home" element={<HomePage />} />
              <Route path="/bids" element={<BidsPage />} />
              <Route path="/observe" element={<ObservePage />} />
              <Route element={<RequireRole allowed={['admin', 'viewer']} />}>
                <Route path="/admin/usage" element={<UsagePage />} />
                <Route path="/admin/activities" element={<ActivitiesPage />} />
              </Route>
              <Route element={<RequireRole allowed={['admin']} />}>
                <Route path="/admin/users" element={<AdminUsersPage />} />
              </Route>
              <Route element={<RequireRole allowed={['admin', 'worker']} />}>
                <Route path="/bids/new" element={<WritingEntryPage />} />
                <Route path="/bids/:id/extract" element={<WritingEntryPage />} />
                <Route path="/bids/:id/plan" element={<WritingPlanPage />} />
                <Route path="/bids/:id/outline" element={<WritingOutlinePage />} />
                <Route path="/bids/:id/write" element={<WritingWritePage />} />
                <Route path="/bids/:id/export" element={<ExportPage />} />
              </Route>
              <Route path="/assets/knowledge" element={<KnowledgePage />} />
              <Route path="/assets/images" element={<ImageLibraryPage />} />
              <Route path="/assets/tenders" element={<PlaceholderPage title="招标讯息" />} />
              <Route path="/assets/qualifications" element={<EnterpriseInfoPage />} />
              <Route path="/audit" element={<BidAuditPage />} />
              <Route element={<RequireRole allowed={['admin', 'worker']} />}>
                <Route path="/settings/ai" element={<AiSettingsPage />} />
              </Route>
            </Route>
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/home" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
