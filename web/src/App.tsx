import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AppShell } from './layouts/AppShell';
import { RequireAuth } from './components/RequireAuth';
import { LoginPage } from './pages/auth/LoginPage';
import { RegisterPage } from './pages/auth/RegisterPage';
import { HomePage } from './pages/home/HomePage';
import { BidsPage } from './pages/bids/BidsPage';
import { WritingEntryPage } from './pages/writing/WritingEntryPage';
import { ExtractPage } from './pages/writing/ExtractPage';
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

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route element={<RequireAuth />}>
          <Route element={<AppShell />}>
            <Route path="/" element={<Navigate to="/home" replace />} />
            <Route path="/home" element={<HomePage />} />
            <Route path="/bids" element={<BidsPage />} />
            <Route path="/bids/new" element={<WritingEntryPage />} />
            <Route path="/bids/:id/extract" element={<ExtractPage />} />
            <Route path="/bids/:id/plan" element={<WritingPlanPage />} />
            <Route path="/bids/:id/outline" element={<WritingOutlinePage />} />
            <Route path="/bids/:id/write" element={<WritingWritePage />} />
            <Route path="/bids/:id/export" element={<ExportPage />} />
            <Route path="/assets/knowledge" element={<KnowledgePage />} />
            <Route path="/assets/images" element={<ImageLibraryPage />} />
            <Route path="/assets/tenders" element={<PlaceholderPage title="招标讯息" />} />
            <Route path="/assets/qualifications" element={<EnterpriseInfoPage />} />
            <Route path="/audit" element={<BidAuditPage />} />
            <Route path="/settings/ai" element={<AiSettingsPage />} />
            <Route path="/account" element={<AccountPage />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/home" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
