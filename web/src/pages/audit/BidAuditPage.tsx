import { useSearchParams } from 'react-router-dom';
import { AuditIntro } from './AuditIntro';
import { AuditReportModal } from './AuditReportModal';
import { AuditSider } from './AuditSider';
import { AuditBidModal, AuditTenderModal } from './AuditUploadModals';
import { AuditWorkspace } from './AuditWorkspace';
import { useAuditActions } from './useAuditActions';
import { useAuditProjects } from './useAuditProjects';
import { useAuditReport } from './useAuditReport';
import './auditPage.css';

export function BidAuditPage() {
  const [searchParams] = useSearchParams();
  const projects = useAuditProjects(searchParams.get('id'));
  const { selected, busy } = projects;
  const actions = useAuditActions(projects);
  const report = useAuditReport(selected);

  return (
    <div className="audit-page">
      <AuditSider
        projects={projects.projects}
        listLoading={projects.listLoading}
        selectedId={projects.selectedId}
        onSelect={projects.setSelectedId}
        onDelete={actions.deleteProject}
        onCreate={actions.openCreate}
      />

      <main className="audit-main">
        {!selected ? (
          <AuditIntro onCreate={actions.openCreate} />
        ) : (
          <AuditWorkspace
            selected={selected}
            busy={busy}
            onCreate={actions.openCreate}
            onConfirmFramework={() => void actions.confirmFramework()}
            onOpenBidUpload={actions.openBidUpload}
            onRunCheck={() => void actions.runCheckJob()}
            onOpenReport={() => void report.openReport()}
          />
        )}
      </main>

      <AuditTenderModal
        open={actions.createOpen}
        busy={busy}
        pendingFile={actions.pendingFile}
        onPick={actions.setPendingFile}
        onCancel={() => actions.setCreateOpen(false)}
        onOk={() => void actions.startReadTender()}
      />
      <AuditBidModal
        open={actions.bidUploadOpen}
        busy={busy}
        pendingFile={actions.pendingBidFile}
        checkTypes={actions.checkTypes}
        onToggleType={actions.toggleCheckType}
        onPick={actions.setPendingBidFile}
        onCancel={() => actions.setBidUploadOpen(false)}
        onOk={() => void actions.uploadBidOnly()}
      />
      <AuditReportModal
        open={report.reportOpen}
        loading={report.reportLoading}
        detail={report.reportDetail}
        selected={selected}
        onClose={() => report.setReportOpen(false)}
        onDetailChange={report.setReportDetail}
      />
    </div>
  );
}
