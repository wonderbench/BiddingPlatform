import {
  CheckCircleOutlined,
  CloudUploadOutlined,
  EllipsisOutlined,
  FileProtectOutlined,
  FileSearchOutlined,
  FileTextOutlined,
  PlusOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons';
import {
  Button,
  Dropdown,
  Empty,
  Modal,
  Space,
  Spin,
  Steps,
  Tag,
  Typography,
  Upload,
  message,
} from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  ApiError,
  type AuditProjectPublic,
  type AuditReportPublic,
  confirmAuditFramework,
  createAuditProject,
  deleteAuditProject,
  downloadAuditReportDocx,
  getAuditProject,
  getAuditReport,
  listAuditProjects,
  pollJobUntilDone,
  runAuditCheck,
  updateAuditFinding,
  uploadAuditBid,
  uploadAuditTender,
} from '../../api/client';

type AuditStatus = AuditProjectPublic['status'];

const STATUS_LABEL: Record<AuditStatus, { text: string; color: string }> = {
  draft: { text: '待上传招文', color: 'default' },
  parsing: { text: '解析中', color: 'processing' },
  ready_check: { text: '待质检', color: 'warning' },
  checking: { text: '质检中', color: 'processing' },
  done: { text: '已出报告', color: 'success' },
  failed: { text: '失败', color: 'error' },
};

const STEP_META = [
  {
    title: '上传招标文件',
    desc: '导入招标文件，作为质检对照基准',
    icon: <CloudUploadOutlined />,
    tone: 'is-blue',
  },
  {
    title: '解析招标信息',
    desc: '提取废标点、资格与响应检查框架',
    icon: <FileSearchOutlined />,
    tone: 'is-cyan',
  },
  {
    title: '上传投标文件',
    desc: '上传待审投标稿，选择质检类型',
    icon: <FileTextOutlined />,
    tone: 'is-green',
  },
  {
    title: '获取检查报告',
    desc: '生成风险分级与整改建议报告',
    icon: <SafetyCertificateOutlined />,
    tone: 'is-orange',
  },
];

function ownerAvatar(nickname: string | null): string {
  const text = (nickname || '用').trim();
  return text.slice(0, 1) || '用';
}

function formatCreatedAt(iso: string): string {
  return dayjs(iso).format('YYYY-MM-DD HH:mm:ss');
}

export function BidAuditPage() {
  const [searchParams] = useSearchParams();
  const deepLinkId = searchParams.get('id');
  const [projects, setProjects] = useState<AuditProjectPublic[]>([]);
  const [listLoading, setListLoading] = useState(true);
  const [selectedId, setSelectedId] = useState<string | null>(deepLinkId);
  const [createOpen, setCreateOpen] = useState(false);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [bidUploadOpen, setBidUploadOpen] = useState(false);
  const [pendingBidFile, setPendingBidFile] = useState<File | null>(null);
  const [checkTypes, setCheckTypes] = useState<Array<'content' | 'seal'>>(['content']);
  const [busy, setBusy] = useState(false);
  const [reportOpen, setReportOpen] = useState(false);
  const [reportDetail, setReportDetail] = useState<AuditReportPublic | null>(null);
  const [reportLoading, setReportLoading] = useState(false);

  const mergeProject = useCallback((updated: AuditProjectPublic) => {
    setProjects((prev) => {
      const idx = prev.findIndex((p) => p.id === updated.id);
      if (idx < 0) return [updated, ...prev];
      const next = [...prev];
      next[idx] = updated;
      return next;
    });
  }, []);

  const refreshList = useCallback(async () => {
    try {
      const rows = await listAuditProjects();
      setProjects(rows);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '加载质检项目失败';
      message.error(msg);
    } finally {
      setListLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshList();
  }, [refreshList]);

  // 深链 ?id=：列表加载后自动选中；若列表暂无则拉取详情并并入
  useEffect(() => {
    if (!deepLinkId) return;
    setSelectedId(deepLinkId);
    if (listLoading) return;
    if (projects.some((p) => p.id === deepLinkId)) return;
    void (async () => {
      try {
        const row = await getAuditProject(deepLinkId);
        mergeProject(row);
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : '深链质检项目不可用';
        message.error(msg);
      }
    })();
  }, [deepLinkId, listLoading, projects, mergeProject]);

  const selected = useMemo(
    () => projects.find((p) => p.id === selectedId) ?? null,
    [projects, selectedId],
  );

  // 刷新后若有进行中的 extract/check Job，自动重挂轮询
  const resumedJobsRef = useRef<Set<string>>(new Set());
  useEffect(() => {
    if (listLoading || !selected) return;
    const jobId =
      selected.status === 'parsing'
        ? selected.extract_job_id
        : selected.status === 'checking'
          ? selected.check_job_id
          : null;
    if (!jobId || resumedJobsRef.current.has(jobId)) return;
    resumedJobsRef.current.add(jobId);
    let cancelled = false;
    setBusy(true);
    void (async () => {
      try {
        const job = await pollJobUntilDone(jobId, { timeoutMs: 300_000 });
        if (cancelled) return;
        const parsed = await getAuditProject(selected.id);
        mergeProject(parsed);
        if (job.status === 'failed') {
          message.error(job.error || '任务失败');
        }
      } catch (err) {
        if (!cancelled) {
          message.error(err instanceof ApiError ? err.message : '恢复任务失败');
        }
      } finally {
        if (!cancelled) setBusy(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [listLoading, selected, mergeProject]);

  const severitySummary = selected?.report_summary?.by_severity;
  const frameworkConfirmed = Boolean(selected?.framework_confirmed_at);

  const openCreate = () => {
    setPendingFile(null);
    setCreateOpen(true);
  };

  const startReadTender = async () => {
    if (!pendingFile) {
      message.warning('请先上传招标文件');
      return;
    }
    const name = pendingFile.name.replace(/\.[^.]+$/, '') || '未命名质检项目';
    setBusy(true);
    message.loading({ content: '正在解析招标信息…', key: 'parse' });
    try {
      const created = await createAuditProject({ name });
      const uploaded = await uploadAuditTender(created.id, pendingFile);
      mergeProject(uploaded);
      setSelectedId(uploaded.id);
      if (uploaded.extract_job_id) {
        const job = await pollJobUntilDone(uploaded.extract_job_id, { timeoutMs: 300_000 });
        const parsed = await getAuditProject(uploaded.id);
        mergeProject(parsed);
        setCreateOpen(false);
        if (job.status === 'failed') {
          message.error({ content: job.error || '招标信息解析失败', key: 'parse' });
        } else {
          message.success({ content: '招标信息解析完成，请确认检查框架', key: 'parse' });
        }
      } else {
        setCreateOpen(false);
        message.success({ content: '招标信息已上传', key: 'parse' });
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '读标失败';
      message.error({ content: msg, key: 'parse' });
    } finally {
      setBusy(false);
    }
  };

  const confirmFramework = async () => {
    if (!selected) return;
    setBusy(true);
    try {
      const updated = await confirmAuditFramework(selected.id);
      mergeProject(updated);
      message.success('检查框架已确认，可上传投标文件');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '确认失败';
      message.error(msg);
    } finally {
      setBusy(false);
    }
  };

  const uploadBidOnly = async () => {
    if (!selected) return;
    if (!pendingBidFile) {
      message.warning('请先上传投标文件');
      return;
    }
    if (checkTypes.length === 0) {
      message.warning('请至少选择一种质检类型');
      return;
    }
    const id = selected.id;
    setBusy(true);
    try {
      const uploaded = await uploadAuditBid(id, pendingBidFile, checkTypes);
      mergeProject(uploaded);
      setBidUploadOpen(false);
      setPendingBidFile(null);
      message.success('投标文件已上传，可开始质检');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '上传失败';
      message.error(msg);
    } finally {
      setBusy(false);
    }
  };

  const runCheckJob = async () => {
    if (!selected) return;
    const id = selected.id;
    setBusy(true);
    message.loading({ content: '正在执行标书审核…', key: 'check' });
    try {
      const started = await runAuditCheck(id);
      mergeProject(started);
      if (started.check_job_id) {
        const job = await pollJobUntilDone(started.check_job_id, { timeoutMs: 300_000 });
        const done = await getAuditProject(id);
        mergeProject(done);
        if (job.status === 'failed') {
          message.error({ content: job.error || '质检失败', key: 'check' });
        } else {
          message.success({ content: '质检报告已生成', key: 'check' });
        }
      } else {
        const done = await getAuditProject(id);
        mergeProject(done);
        message.success({ content: '质检报告已生成', key: 'check' });
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '质检失败';
      message.error({ content: msg, key: 'check' });
      void refreshList();
    } finally {
      setBusy(false);
    }
  };

  const deleteProject = (id: string) => {
    Modal.confirm({
      title: '删除质检项目',
      content: '删除后不可恢复，是否继续？',
      okType: 'danger',
      onOk: async () => {
        try {
          await deleteAuditProject(id);
          setProjects((prev) => prev.filter((p) => p.id !== id));
          if (selectedId === id) setSelectedId(null);
          message.success('已删除');
        } catch (err) {
          const msg = err instanceof ApiError ? err.message : '删除失败';
          message.error(msg);
        }
      },
    });
  };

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

  const toggleCheckType = (type: 'content' | 'seal') => {
    setCheckTypes((prev) =>
      prev.includes(type) ? prev.filter((t) => t !== type) : [...prev, type],
    );
  };

  return (
    <div className="audit-page">
      <aside className="audit-sider">
        <div className="audit-sider-head">我的项目</div>
        <div className="audit-sider-list">
          {listLoading ? (
            <div className="audit-sider-empty">
              <Spin />
            </div>
          ) : projects.length === 0 ? (
            <div className="audit-sider-empty">
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="暂无项目，您可先新建项目"
              />
            </div>
          ) : (
            projects.map((p) => (
              <button
                key={p.id}
                type="button"
                className={`audit-card ${selectedId === p.id ? 'is-active' : ''}`}
                onClick={() => setSelectedId(p.id)}
              >
                <div className="audit-card-top">
                  <div className="audit-card-name" title={p.name}>
                    {p.name}
                  </div>
                  <Dropdown
                    trigger={['click']}
                    menu={{
                      items: [
                        {
                          key: 'delete',
                          label: '删除',
                          danger: true,
                          onClick: () => deleteProject(p.id),
                        },
                      ],
                    }}
                  >
                    <span
                      className="audit-card-more"
                      onClick={(e) => e.stopPropagation()}
                      role="presentation"
                    >
                      <EllipsisOutlined />
                    </span>
                  </Dropdown>
                </div>
                <div className="audit-card-meta">
                  <span className="audit-avatar">{ownerAvatar(p.owner_nickname)}</span>
                  <Tag color={STATUS_LABEL[p.status].color}>
                    {STATUS_LABEL[p.status].text}
                  </Tag>
                </div>
                <div className="audit-card-time">{formatCreatedAt(p.created_at)}</div>
              </button>
            ))
          )}
        </div>
        <div className="audit-sider-foot">
          <Button type="primary" block icon={<PlusOutlined />} onClick={openCreate}>
            新建项目
          </Button>
        </div>
      </aside>

      <main className="audit-main">
        {!selected ? (
          <div className="audit-intro">
            <div className="audit-intro-badge">
              <FileProtectOutlined /> 独立质检
            </div>
            <h2 className="audit-intro-title">
              投标文件 <span>深度解析报告</span>
            </h2>
            <p className="audit-intro-desc">四步极简操作，自动生成专业质检报告</p>

            <div className="audit-steps-row">
              {STEP_META.map((step, index) => (
                <div key={step.title} className="audit-step-wrap">
                  <div className={`audit-step-card ${step.tone}`}>
                    <div className="audit-step-index">第{index + 1}步</div>
                    <div className="audit-step-icon">{step.icon}</div>
                    <div className="audit-step-title">{step.title}</div>
                    <div className="audit-step-desc">{step.desc}</div>
                  </div>
                  {index < STEP_META.length - 1 ? (
                    <div className="audit-step-arrow" aria-hidden>
                      →
                    </div>
                  ) : null}
                </div>
              ))}
            </div>

            <Button type="primary" size="large" icon={<PlusOutlined />} onClick={openCreate}>
              新建质检项目
            </Button>
          </div>
        ) : (
          <div className="audit-workspace">
            <div className="audit-workspace-head">
              <div>
                <h2 className="audit-workspace-title">{selected.name}</h2>
                <div className="audit-workspace-sub">
                  <Tag color={STATUS_LABEL[selected.status].color}>
                    {STATUS_LABEL[selected.status].text}
                  </Tag>
                  {selected.tender_name ? (
                    <span>招标文件：{selected.tender_name}</span>
                  ) : null}
                  {selected.bid_name ? (
                    <span>投标文件：{selected.bid_name}</span>
                  ) : null}
                  {selected.source_project_id ? (
                    <span>
                      来源标书：
                      <Link to={`/bids/${selected.source_project_id}/write`}>回到写标</Link>
                    </span>
                  ) : null}
                </div>
              </div>
              <Button onClick={openCreate} icon={<PlusOutlined />}>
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
                        onClick={() => void confirmFramework()}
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
                          onClick={() => void runCheckJob()}
                        >
                          开始质检
                        </Button>
                      ) : null}
                    </>
                  ) : (
                    <Button
                      type="primary"
                      disabled={
                        busy ||
                        selected.status === 'parsing' ||
                        selected.step < 2 ||
                        !frameworkConfirmed
                      }
                      onClick={() => {
                        setPendingBidFile(null);
                        setCheckTypes(['content']);
                        setBidUploadOpen(true);
                      }}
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
                      <Button type="primary" onClick={() => void openReport()}>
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
        )}
      </main>

      <Modal
        title="上传招标文件"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        footer={[
          <Button key="cancel" onClick={() => setCreateOpen(false)}>
            取消
          </Button>,
          <Button key="ok" type="primary" loading={busy} onClick={() => void startReadTender()}>
            开始读标
          </Button>,
        ]}
        destroyOnHidden
        width={560}
      >
        <Upload.Dragger
          accept=".docx,.txt,.md,.markdown"
          maxCount={1}
          showUploadList={false}
          beforeUpload={(file) => {
            if (file.size > 50 * 1024 * 1024) {
              message.error('单个文件最大 50MB');
              return Upload.LIST_IGNORE;
            }
            setPendingFile(file);
            return false;
          }}
          className="audit-upload-dragger"
        >
          <p className="audit-upload-icon">
            <CloudUploadOutlined />
          </p>
          <p className="audit-upload-title">
            {pendingFile ? pendingFile.name : '将文件拖拽至此区域，或点击添加'}
          </p>
          <p className="audit-upload-hint">支持 .docx、.txt、.md，仅 1 个文件，最大 50MB</p>
        </Upload.Dragger>
      </Modal>

      <Modal
        title="上传投标文件"
        open={bidUploadOpen}
        onCancel={() => setBidUploadOpen(false)}
        footer={[
          <Button key="cancel" onClick={() => setBidUploadOpen(false)}>
            取消
          </Button>,
          <Button key="ok" type="primary" loading={busy} onClick={() => void uploadBidOnly()}>
            确认上传
          </Button>,
        ]}
        destroyOnHidden
        width={640}
      >
        <div className="audit-check-type-row">
          <div className="audit-check-type-label">选择质检类型</div>
          <div className="audit-check-type-cards">
            <button
              type="button"
              className={`audit-type-card ${checkTypes.includes('content') ? 'is-active' : ''}`}
              onClick={() => toggleCheckType('content')}
            >
              <div className="title">内容质检</div>
              <div className="desc">对比招标要求，识别错漏、不一致与规范性问题</div>
            </button>
            <button
              type="button"
              className={`audit-type-card ${checkTypes.includes('seal') ? 'is-active' : ''}`}
              onClick={() => toggleCheckType('seal')}
            >
              <div className="title">签章质检</div>
              <div className="desc">识别签章是否齐全、规范（多模态通道）</div>
            </button>
          </div>
        </div>
        <Upload.Dragger
          accept=".docx,.txt,.md,.markdown"
          maxCount={1}
          showUploadList={false}
          beforeUpload={(file) => {
            if (file.size > 50 * 1024 * 1024) {
              message.error('单个文件最大 50MB');
              return Upload.LIST_IGNORE;
            }
            setPendingBidFile(file);
            return false;
          }}
          className="audit-upload-dragger"
        >
          <p className="audit-upload-icon">
            <CloudUploadOutlined />
          </p>
          <p className="audit-upload-title">
            {pendingBidFile ? pendingBidFile.name : '将投标文件拖拽至此区域，或点击添加'}
          </p>
          <p className="audit-upload-hint">支持 .docx、.txt、.md，仅 1 个文件，最大 50MB</p>
        </Upload.Dragger>
      </Modal>

      <Modal
        title="质检报告"
        open={reportOpen}
        onCancel={() => setReportOpen(false)}
        footer={null}
        width={720}
        destroyOnHidden
      >
        {reportLoading ? (
          <Spin />
        ) : reportDetail ? (
          <div className="audit-report-modal">
            <p>{String(reportDetail.summary.conclusion ?? '')}</p>
            {selected?.report_ready ? (
              <Button
                type="primary"
                style={{ marginBottom: 12 }}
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
            <ul className="audit-framework-list">
              {reportDetail.findings.map((f) => (
                <li key={f.id}>
                  <Tag
                    color={
                      f.severity === 'high'
                        ? 'red'
                        : f.severity === 'medium'
                          ? 'orange'
                          : 'default'
                    }
                  >
                    {f.severity}
                  </Tag>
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
                          onClick={() => {
                            void (async () => {
                              try {
                                await updateAuditFinding(selected.id, f.id, {
                                  status: 'resolved',
                                  review_note: '已整改',
                                });
                                message.success('已标记为已整改');
                                const report = await getAuditReport(selected.id);
                                setReportDetail(report);
                              } catch (err) {
                                message.error(
                                  err instanceof ApiError ? err.message : '更新失败',
                                );
                              }
                            })();
                          }}
                        >
                          已整改
                        </Button>
                        <Button
                          size="small"
                          disabled={f.status === 'ignored'}
                          onClick={() => {
                            void (async () => {
                              try {
                                await updateAuditFinding(selected.id, f.id, {
                                  status: 'ignored',
                                  review_note: '已忽略',
                                });
                                message.success('已忽略');
                                const report = await getAuditReport(selected.id);
                                setReportDetail(report);
                              } catch (err) {
                                message.error(
                                  err instanceof ApiError ? err.message : '更新失败',
                                );
                              }
                            })();
                          }}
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
    </div>
  );
}
