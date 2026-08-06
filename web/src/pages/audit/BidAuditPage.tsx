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
  Steps,
  Tag,
  Upload,
  message,
} from 'antd';
import dayjs from 'dayjs';
import { useMemo, useState } from 'react';
import { currentUser } from '../../data/mock';

type AuditStep = 0 | 1 | 2 | 3;
type AuditStatus = 'draft' | 'parsing' | 'ready_check' | 'checking' | 'done' | 'failed';

interface AuditProject {
  id: string;
  name: string;
  ownerName: string;
  createdAt: string;
  status: AuditStatus;
  step: AuditStep;
  tenderFileName?: string;
  bidFileName?: string;
  checkTypes?: Array<'content' | 'seal'>;
  riskCount?: number;
}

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

const initialProjects: AuditProject[] = [];

export function BidAuditPage() {
  const [projects, setProjects] = useState<AuditProject[]>(initialProjects);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [bidUploadOpen, setBidUploadOpen] = useState(false);
  const [pendingBidFile, setPendingBidFile] = useState<File | null>(null);
  const [checkTypes, setCheckTypes] = useState<Array<'content' | 'seal'>>(['content']);

  const selected = useMemo(
    () => projects.find((p) => p.id === selectedId) ?? null,
    [projects, selectedId],
  );

  const openCreate = () => {
    setPendingFile(null);
    setCreateOpen(true);
  };

  const startReadTender = () => {
    if (!pendingFile) {
      message.warning('请先上传招标文件');
      return;
    }
    const id = `audit-${Date.now()}`;
    const name = pendingFile.name.replace(/\.[^.]+$/, '') || '未命名质检项目';
    const project: AuditProject = {
      id,
      name,
      ownerName: currentUser.nickname.slice(0, 1) || '用',
      createdAt: dayjs().format('YYYY-MM-DD HH:mm:ss'),
      status: 'parsing',
      step: 1,
      tenderFileName: pendingFile.name,
    };
    setProjects((prev) => [project, ...prev]);
    setSelectedId(id);
    setCreateOpen(false);
    message.loading({ content: '正在解析招标信息…', key: 'parse' });
    window.setTimeout(() => {
      setProjects((prev) =>
        prev.map((p) =>
          p.id === id ? { ...p, status: 'ready_check', step: 2 } : p,
        ),
      );
      message.success({ content: '招标信息解析完成，可上传投标文件', key: 'parse' });
    }, 1200);
  };

  const startCheck = () => {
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
    setBidUploadOpen(false);
    setProjects((prev) =>
      prev.map((p) =>
        p.id === id
          ? {
              ...p,
              status: 'checking',
              step: 3,
              bidFileName: pendingBidFile.name,
              checkTypes: [...checkTypes],
            }
          : p,
      ),
    );
    message.loading({ content: '正在执行标书审核…', key: 'check' });
    window.setTimeout(() => {
      setProjects((prev) =>
        prev.map((p) =>
          p.id === id
            ? { ...p, status: 'done', step: 3, riskCount: 6 }
            : p,
        ),
      );
      message.success({ content: '质检报告已生成（演示）', key: 'check' });
    }, 1400);
  };

  const deleteProject = (id: string) => {
    Modal.confirm({
      title: '删除质检项目',
      content: '删除后不可恢复，是否继续？',
      okType: 'danger',
      onOk: () => {
        setProjects((prev) => prev.filter((p) => p.id !== id));
        if (selectedId === id) setSelectedId(null);
        message.success('已删除');
      },
    });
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
          {projects.length === 0 ? (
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
                  <span className="audit-avatar">{p.ownerName}</span>
                  <Tag color={STATUS_LABEL[p.status].color}>
                    {STATUS_LABEL[p.status].text}
                  </Tag>
                </div>
                <div className="audit-card-time">{p.createdAt}</div>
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
                  {selected.tenderFileName ? (
                    <span>招标文件：{selected.tenderFileName}</span>
                  ) : null}
                  {selected.bidFileName ? (
                    <span>投标文件：{selected.bidFileName}</span>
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
                  {selected.tenderFileName ? (
                    <div className="audit-file-row">
                      <FileTextOutlined />
                      <span>{selected.tenderFileName}</span>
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
                  {selected.step >= 1 && selected.status !== 'parsing' ? (
                    <ul className="audit-framework-list">
                      <li>废标风险条款（演示 12 项）</li>
                      <li>资格与响应完整性（演示 8 项）</li>
                      <li>暗标与格式规范（演示 5 项）</li>
                      <li className="is-muted">后续支持智能提取 / 上传自定义框架</li>
                    </ul>
                  ) : (
                    <div className="audit-panel-hint">解析招标信息后生成检查框架</div>
                  )}
                </div>
              </section>

              <section className="audit-panel">
                <div className="audit-panel-title">3. 投标文件与质检类型</div>
                <div className="audit-panel-body">
                  {selected.bidFileName ? (
                    <>
                      <div className="audit-file-row">
                        <FileTextOutlined />
                        <span>{selected.bidFileName}</span>
                        <CheckCircleOutlined className="is-ok" />
                      </div>
                      <div className="audit-type-tags">
                        {(selected.checkTypes || []).map((t) => (
                          <Tag key={t} color="blue">
                            {t === 'content' ? '内容质检' : '签章质检'}
                          </Tag>
                        ))}
                      </div>
                    </>
                  ) : (
                    <Button
                      type="primary"
                      disabled={selected.status === 'parsing' || selected.step < 2}
                      onClick={() => {
                        setPendingBidFile(null);
                        setCheckTypes(['content']);
                        setBidUploadOpen(true);
                      }}
                    >
                      上传投标文件并开始质检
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
                        <span className="num">{selected.riskCount ?? 0}</span>
                        <span className="label">项风险待处理</span>
                      </div>
                      <ul>
                        <li>高风险（废标类）：2</li>
                        <li>中风险（响应缺失）：3</li>
                        <li>低风险（格式/暗标）：1</li>
                      </ul>
                      <Button type="primary">查看完整报告</Button>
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
          <Button key="ok" type="primary" onClick={startReadTender}>
            开始读标
          </Button>,
        ]}
        destroyOnHidden
        width={560}
      >
        <Upload.Dragger
          accept=".doc,.docx,.pdf"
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
          <p className="audit-upload-hint">支持 .docx、.pdf，仅 1 个文件，最大 50MB</p>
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
          <Button key="ok" type="primary" onClick={startCheck}>
            开始质检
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
          accept=".doc,.docx,.pdf"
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
          <p className="audit-upload-hint">支持 .docx、.pdf，仅 1 个文件，最大 50MB</p>
        </Upload.Dragger>
      </Modal>
    </div>
  );
}
