import { CheckCircleOutlined, FileTextOutlined, PlusOutlined } from '@ant-design/icons';
import { Button, Empty, Steps, Tag } from 'antd';
import { Link } from 'react-router-dom';
import { downloadAuditReportDocx, type AuditProjectPublic } from '../../api/client';
import { STATUS_LABEL, STEP_META } from './auditMeta';

type Props = {
  selected: AuditProjectPublic;
  busy: boolean;
  onCreate: () => void;
  onConfirmFramework: () => void;
  onOpenBidUpload: () => void;
  onRunCheck: () => void;
  onOpenReport: () => void;
};

/** 质检页主区：四步面板（招标文件 / 检查框架 / 投标文件 / 报告）。 */
export function AuditWorkspace({
  selected,
  busy,
  onCreate,
  onConfirmFramework,
  onOpenBidUpload,
  onRunCheck,
  onOpenReport,
}: Props) {
  const severitySummary = selected.report_summary?.by_severity;
  const frameworkConfirmed = Boolean(selected.framework_confirmed_at);

  return (
    <div className="audit-workspace">
      <div className="audit-workspace-head">
        <div>
          <h2 className="audit-workspace-title">{selected.name}</h2>
          <div className="audit-workspace-sub">
            <Tag color={STATUS_LABEL[selected.status].color}>
              {STATUS_LABEL[selected.status].text}
            </Tag>
            {selected.tender_name ? <span>招标文件：{selected.tender_name}</span> : null}
            {selected.bid_name ? <span>投标文件：{selected.bid_name}</span> : null}
            {selected.source_project_id ? (
              <span>
                来源标书：
                <Link to={`/bids/${selected.source_project_id}/write`}>回到写标</Link>
              </span>
            ) : null}
          </div>
        </div>
        <Button onClick={onCreate} icon={<PlusOutlined />}>
          新建项目
        </Button>
      </div>

      <Steps
        current={selected.step}
        items={STEP_META.map((s) => ({ title: s.title }))}
        className="audit-workspace-steps"
      />

      <div className="audit-panel-grid">
        <section className="audit-panel">
          <div className="audit-panel-title">1. 招标文件</div>
          <div className="audit-panel-body">
            {selected.tender_name ? (
              <div className="audit-file-row">
                <FileTextOutlined />
                <span>{selected.tender_name}</span>
                <CheckCircleOutlined className="is-ok" />
              </div>
            ) : (
              <Empty description="尚未上传" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            )}
          </div>
        </section>

        <section className="audit-panel">
          <div className="audit-panel-title">2. 检查框架</div>
          <div className="audit-panel-body">
            {selected.step >= 1 && selected.status !== 'parsing' && selected.framework?.groups ? (
              <>
                <ul className="audit-framework-list">
                  {selected.framework.groups.map((g) => (
                    <li key={g.key}>
                      {g.title}（{g.count} 项）
                    </li>
                  ))}
                </ul>
                <Button
                  type="primary"
                  disabled={busy || frameworkConfirmed}
                  onClick={onConfirmFramework}
                  style={{ marginTop: 12 }}
                >
                  {frameworkConfirmed ? '框架已确认' : '确认检查框架'}
                </Button>
              </>
            ) : selected.status === 'parsing' ? (
              <div className="audit-panel-hint">正在提取检查框架…</div>
            ) : (
              <div className="audit-panel-hint">解析招标信息后生成检查框架</div>
            )}
          </div>
        </section>

        <section className="audit-panel">
          <div className="audit-panel-title">3. 投标文件与质检类型</div>
          <div className="audit-panel-body">
            {selected.bid_name ? (
              <>
                <div className="audit-file-row">
                  <FileTextOutlined />
                  <span>{selected.bid_name}</span>
                  <CheckCircleOutlined className="is-ok" />
                </div>
                <div className="audit-type-tags">
                  {(selected.check_types || []).map((t) => (
                    <Tag key={t} color="blue">
                      {t === 'content' ? '内容质检' : '签章质检'}
                    </Tag>
                  ))}
                </div>
                {selected.status !== 'checking' && selected.status !== 'done' ? (
                  <Button
                    type="primary"
                    loading={busy}
                    style={{ marginTop: 12 }}
                    onClick={onRunCheck}
                  >
                    开始质检
                  </Button>
                ) : null}
              </>
            ) : (
              <Button
                type="primary"
                disabled={
                  busy || selected.status === 'parsing' || selected.step < 2 || !frameworkConfirmed
                }
                onClick={onOpenBidUpload}
              >
                上传投标文件
              </Button>
            )}
          </div>
        </section>

        <section className="audit-panel">
          <div className="audit-panel-title">4. 质检报告</div>
          <div className="audit-panel-body">
            {selected.status === 'done' ? (
              <div className="audit-report-summary">
                <div className="audit-report-score">
                  <span className="num">{selected.risk_count ?? 0}</span>
                  <span className="label">项风险待处理</span>
                </div>
                <ul>
                  <li>高风险（废标类）：{severitySummary?.high ?? 0}</li>
                  <li>中风险（响应缺失）：{severitySummary?.medium ?? 0}</li>
                  <li>低风险（格式/暗标）：{severitySummary?.low ?? 0}</li>
                </ul>
                <Button type="primary" onClick={onOpenReport}>
                  查看完整报告
                </Button>
                {selected.report_ready ? (
                  <Button
                    style={{ marginLeft: 8 }}
                    onClick={() =>
                      void downloadAuditReportDocx(
                        selected.id,
                        `${selected.name || '质检报告'}.docx`,
                      )
                    }
                  >
                    下载 DOCX 报告
                  </Button>
                ) : null}
              </div>
            ) : selected.status === 'checking' ? (
              <div className="audit-panel-hint">质检进行中，请稍候…</div>
            ) : (
              <div className="audit-panel-hint">完成投标文件质检后生成报告</div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
