import { message } from 'antd';
import { useState } from 'react';
import {
  ApiError,
  getAuditReport,
  type AuditProjectPublic,
  type AuditReportPublic,
} from '../../api/client';

/** 报告弹窗的开合与明细加载。 */
export function useAuditReport(selected: AuditProjectPublic | null) {
  const [reportOpen, setReportOpen] = useState(false);
  const [reportDetail, setReportDetail] = useState<AuditReportPublic | null>(null);
  const [reportLoading, setReportLoading] = useState(false);

  const openReport = async () => {
    if (!selected) return;
    setReportOpen(true);
    setReportLoading(true);
    setReportDetail(null);
    try {
      const data = await getAuditReport(selected.id);
      setReportDetail(data);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '加载报告失败';
      message.error(msg);
      setReportOpen(false);
    } finally {
      setReportLoading(false);
    }
  };

  return { reportOpen, setReportOpen, reportDetail, setReportDetail, reportLoading, openReport };
}
