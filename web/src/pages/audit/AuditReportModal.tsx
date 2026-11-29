import { Button, Empty, Modal, Space, Spin, Tag, Typography, message } from 'antd';
import {
  ApiError,
  downloadAuditReportDocx,
  getAuditReport,
  updateAuditFinding,
  type AuditProjectPublic,
  type AuditReportPublic,
} from '../../api/client';

type Props = {
  open: boolean;
  loading: boolean;
  detail: AuditReportPublic | null;
  selected: AuditProjectPublic | null;
  onClose: () => void;
  onDetailChange: (report: AuditReportPublic) => void;
};

function severityColor(severity: string): string {
  if (severity === 'high') return 'red';
  if (severity === 'medium') return 'orange';
  return 'default';
}

/** 质检报告弹窗：结论、DOCX 下载与逐条整改/忽略。 */
export function AuditReportModal({
  open,
  loading,
  detail,
  selected,
  onClose,
  onDetailChange,
}: Props) {
  const markFinding = async (
    project: AuditProjectPublic,
    findingId: string,
    status: 'resolved' | 'ignored',
  ) => {
    try {
      await updateAuditFinding(project.id, findingId, {
        status,
        review_note: status === 'resolved' ? '已整改' : '已忽略',
      });
      message.success(status === 'resolved' ? '已标记为已整改' : '已忽略');
      onDetailChange(await getAuditReport(project.id));
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '更新失败');
    }
  };

  return (
    <Modal title="质检报告" open={open} onCancel={onClose} footer={null} width={720} destroyOnHidden>
      {loading ? (
        <Spin />
      ) : detail ? (
        <div className="audit-report-modal">
          <p>{String(detail.summary.conclusion ?? '')}</p>
          {selected?.report_ready ? (
            <Button
              type="primary"
              style={{ marginBottom: 12 }}
              onClick={() =>
                void downloadAuditReportDocx(selected.id, `${selected.name || '质检报告'}.docx`)
              }
            >
              下载 DOCX 报告
            </Button>
          ) : null}
          <ul className="audit-framework-list">
            {detail.findings.map((f) => (
              <li key={f.id}>
                <Tag color={severityColor(f.severity)}>{f.severity}</Tag>
                <Tag>{f.status}</Tag>
                <strong>{f.title}</strong>
                {f.chapter_title ? (
                  <Typography.Text type="secondary" style={{ marginLeft: 8 }}>
                    · {f.chapter_title}
                  </Typography.Text>
                ) : null}
                {' — '}
                {f.detail}
                {selected ? (
                  <div style={{ marginTop: 8 }}>
                    <Space size="small">
                      <Button
                        size="small"
                        disabled={f.status === 'resolved'}
                        onClick={() => void markFinding(selected, f.id, 'resolved')}
                      >
                        已整改
                      </Button>
                      <Button
                        size="small"
                        disabled={f.status === 'ignored'}
                        onClick={() => void markFinding(selected, f.id, 'ignored')}
                      >
                        忽略
                      </Button>
                    </Space>
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <Empty description="暂无报告数据" />
      )}
    </Modal>
  );
}
