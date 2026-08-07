import {
  CheckOutlined,
  CloudUploadOutlined,
  ExperimentOutlined,
  EyeOutlined,
  FastForwardOutlined,
  FileSearchOutlined,
  FileWordOutlined,
  InboxOutlined,
  ReloadOutlined,
  RocketOutlined,
  ThunderboltOutlined,
  TrophyOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { Alert, Button, Input, InputNumber, Modal, Select, Space, Table, Upload, message } from 'antd';
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ApiError,
  confirmParseResult,
  createProject,
  fetchProject,
  getParseResult,
  listKnowledge,
  patchParseResult,
  pollJobUntilDone,
  startProjectParse,
  updateProject,
  uploadProjectSource,
  type KnowledgeItemPublic,
  type ParseResultPublic,
} from '../../api/client';
import { SectionBar, WritingFooterBar, WritingShell } from '../../layouts/WritingShell';
import {
  coerceScoreItems,
  emptyScoreItem,
  formatScoreItemsText,
  parseScoreTextToItems,
  type ScoreItem,
} from '../../utils/scoreItems';

const extractModes: {
  key: 'light' | 'quality';
  title: string;
  desc: string;
  icon: ReactNode;
}[] = [
  {
    key: 'light',
    title: '轻量识别',
    desc: '速度快，适合常规招文快速提取关键字段。',
    icon: <FastForwardOutlined />,
  },
  {
    key: 'quality',
    title: '高质量识别',
    desc: '更完整解析条款与清单，适合复杂标书。',
    icon: <ExperimentOutlined />,
  },
];

const modelOptions: {
  key: 'standard' | 'flagship' | 'expert';
  title: string;
  desc: string;
  icon: ReactNode;
}[] = [
  {
    key: 'standard',
    title: '标准模型',
    desc: '稳定均衡，满足多数技术标写作场景。',
    icon: <ThunderboltOutlined />,
  },
  {
    key: 'flagship',
    title: '旗舰模型',
    desc: '更深逻辑与评分响应，提升方案专业度。',
    icon: <RocketOutlined />,
  },
  {
    key: 'expert',
    title: '专家模型',
    desc: '行业专家级表达，适合高竞争项目。',
    icon: <TrophyOutlined />,
  },
];

type BizKey = '服务' | '工程' | '货物' | '监理' | 'IT信息' | '其他';

const bizOptions: { key: BizKey; label: string }[] = [
  { key: '服务', label: '服务' },
  { key: '工程', label: '工程' },
  { key: '货物', label: '货物' },
  { key: '监理', label: '监理' },
  { key: 'IT信息', label: 'IT信息' },
  { key: '其他', label: '其他' },
];

const basisModes = [
  '按技术评分项',
  '按技术标目录要求',
  '按已有目录生成',
  '按分部分项',
] as const;

function guessBiz(fileName: string): BizKey {
  const n = fileName.toLowerCase();
  if (/公路|道路|养护|桥梁|隧道|市政|管网|排水|环卫|建筑|房建|装修/.test(n)) {
    return '工程';
  }
  if (/监理/.test(n)) return '监理';
  if (/货物|设备|采购|物资/.test(n)) return '货物';
  if (/信息|软件|系统|it|智能/.test(n)) return 'IT信息';
  if (/服务|运维|咨询/.test(n)) return '服务';
  return '工程';
}

const overviewSeed = `1. 本项目位于苏州市相城区黄埭镇，服务期自 2026 年 1 月起共 1 年。
2. 养护范围涵盖镇级道路及相关附属设施，工作内容包括市政、绿化、排水等综合养护。
3. 养护承包单位应及时响应突发事件，按招标文件时限完成抢修与处置。
4. 投标人须具备相应养护业绩与人员配置，并满足资格审查要求。
5. 本项目不允许转包；分包须符合招标文件约定并经招标人同意。`;

const boqSeed = `9. 电力电缆头：
   1. 名称：铜芯电力电缆头制作安装
   2. 规格：YJLV22-8.7/15kV-3×240
   3. 单位：个；数量：按实计量
10. 小电器：
   1. 名称：开关电源
   2. 规格：按设计及现场核定
   3. 单位：套；数量：按实计量
11. 道路保洁、绿化养护、排水设施维护等综合养护项目，按实计量。`;

const scoreSeed = `第12项 冬季等季节性施工措施（4分）
方案内容详细完整、措施可行、针对性强、完全满足项目实际需要的，得 4 分；
方案内容较完整、措施基本可行、能够满足项目实际需要的，得 2 分；
方案内容简单、措施针对性不强或明显不符合项目实际的，不得分。

第13项 质量保证措施（6分）
质量目标明确、组织机构健全、过程控制措施齐全的，得 6 分；
基本满足要求的，得 3 分；不满足要求的，不得分。`;

const tocRequireSeed = `一、总体说明
二、施工组织与进度计划
三、质量与安全保证措施
四、季节性施工与应急预案
五、人员与设备配置
……（按技术标目录要求提取，可编辑）`;

const existingTocSeed = `第一章 工程概况及编制依据
  第一节 工程概况
  第二节 编制依据
第二章 总体施工部署
第三章 主要分部分项施工方案
……（粘贴或提取已有目录后显示于此）`;

const boqBasisSeed = `依据工程量清单生成分部分项目录：
1. 综合养护
2. 道路保洁
3. 绿化养护
4. 排水设施维护
5. 应急抢修
……`;

/** 第①步：提取基础信息（服务配置 / 招文 / 类型 / 名称 + 项目信息） */
export function WritingEntryPage() {
  const navigate = useNavigate();
  const { id: routeId } = useParams();
  const [projectId, setProjectId] = useState<string | undefined>(routeId);
  const bidId = projectId || routeId || 'new';

  const [creating, setCreating] = useState(!routeId);
  const [extractMode, setExtractMode] = useState<'light' | 'quality'>('quality');
  const [model, setModel] = useState<'standard' | 'flagship' | 'expert'>('flagship');
  const [bizKey, setBizKey] = useState<BizKey | ''>('');
  const [title, setTitle] = useState('');
  const [fileName, setFileName] = useState('');
  const [sourceKind, setSourceKind] = useState<'original' | 'md' | null>(null);
  const [sourceFileId, setSourceFileId] = useState<string | null>(null);
  const [recognizing, setRecognizing] = useState(false);
  const [extracted, setExtracted] = useState(false);
  const [jobStatus, setJobStatus] = useState<string | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const [savingManual, setSavingManual] = useState(false);
  const [knowledgeIds, setKnowledgeIds] = useState<string[]>([]);
  const [knowledgeOptions, setKnowledgeOptions] = useState<KnowledgeItemPublic[]>([]);
  const [savingKnowledge, setSavingKnowledge] = useState(false);

  // /bids/new：先创建真实项目，再落到 /bids/:id/extract
  useEffect(() => {
    if (routeId) {
      setProjectId(routeId);
      setCreating(false);
      return;
    }
    let cancelled = false;
    (async () => {
      setCreating(true);
      try {
        const project = await createProject({
          title: '未命名方案',
          biz_type: '其他',
          current_step: 'extract',
        });
        if (cancelled) return;
        setProjectId(project.id);
        setTitle(project.title);
        setBizKey((project.biz_type as BizKey) || '其他');
        setKnowledgeIds(project.knowledge_ids ?? []);
        navigate(`/bids/${project.id}/extract`, { replace: true });
      } catch (err) {
        if (!cancelled) {
          const msg = err instanceof ApiError ? err.message : '创建项目失败';
          message.error(msg);
        }
      } finally {
        if (!cancelled) setCreating(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [routeId, navigate]);

  // 已有项目：回填标题/类型/知识库引用；并加载可选知识库列表
  useEffect(() => {
    const id = projectId || routeId;
    if (!id) return;
    let cancelled = false;
    (async () => {
      try {
        const [project, items] = await Promise.all([fetchProject(id), listKnowledge()]);
        if (cancelled) return;
        setTitle((t) => t || project.title);
        setBizKey((prev) => prev || ((project.biz_type as BizKey) || '其他'));
        setKnowledgeIds(project.knowledge_ids ?? []);
        setKnowledgeOptions(items.filter((it) => it.status === 'ready'));
      } catch {
        // 非阻断：页面仍可继续上传/补录
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [projectId, routeId]);

  const [basis, setBasis] = useState<(typeof basisModes)[number]>(basisModes[0]);
  const [overview, setOverview] = useState('');
  const [boq, setBoq] = useState('');
  const [scoreItems, setScoreItems] = useState<ScoreItem[]>([]);
  const [darkCreate, setDarkCreate] = useState('');
  const [darkLayout, setDarkLayout] = useState('');
  const [editing, setEditing] = useState<
    'overview' | 'boq' | 'basis' | 'darkCreate' | 'darkLayout' | null
  >(null);

  const scoreText = useMemo(() => formatScoreItemsText(scoreItems), [scoreItems]);

  const basisBody = useMemo(() => {
    switch (basis) {
      case '按技术评分项':
        return scoreText;
      case '按技术标目录要求':
        return tocRequireSeed;
      case '按已有目录生成':
        return existingTocSeed;
      case '按分部分项':
        return boqBasisSeed;
      default:
        return scoreText;
    }
  }, [basis, scoreText]);

  const editorValue = useMemo(() => {
    if (editing === 'overview') return overview;
    if (editing === 'boq') return boq;
    if (editing === 'basis') return basisBody;
    if (editing === 'darkCreate') return darkCreate;
    if (editing === 'darkLayout') return darkLayout;
    return '';
  }, [editing, overview, boq, basisBody, darkCreate, darkLayout]);

  const editorTitle = useMemo(() => {
    if (editing === 'overview') return '工程概况';
    if (editing === 'boq') return '工程量清单';
    if (editing === 'basis') return basis;
    if (editing === 'darkCreate') return '暗标创作要求';
    if (editing === 'darkLayout') return '暗标排版要求';
    return '';
  }, [editing, basis]);

  const editingScoreTable = editing === 'basis' && basis === '按技术评分项';

  const setEditorValue = (v: string) => {
    if (editing === 'overview') setOverview(v);
    else if (editing === 'boq') setBoq(v);
    else if (editing === 'basis' && basis === '按技术评分项') {
      // 粘贴整段文本时拆成逐项，避免再落回单 blob
      setScoreItems(parseScoreTextToItems(v));
    } else if (editing === 'darkCreate') setDarkCreate(v);
    else if (editing === 'darkLayout') setDarkLayout(v);
  };

  const applyParseResult = (result: ParseResultPublic, name: string) => {
    const ov = result.overview;
    let summary = '';
    let resultTitle = '';
    if (typeof ov === 'string') {
      summary = ov;
    } else if (ov && typeof ov === 'object') {
      const obj = ov as Record<string, unknown>;
      resultTitle = typeof obj.title === 'string' ? obj.title : '';
      if (typeof obj.summary === 'string') summary = obj.summary;
      else if (Array.isArray(obj.sections)) summary = (obj.sections as string[]).join('\n');
    }
    const fromApi = coerceScoreItems(result.scores);
    const nextScores = fromApi.length > 0 ? fromApi : parseScoreTextToItems(scoreSeed);

    setBizKey((prev) => prev || guessBiz(name));
    setTitle((t) => t.trim() || resultTitle || name.replace(/\.[^.]+$/, '') || '未命名方案');
    setOverview(summary || overviewSeed);
    setBoq(boqSeed);
    setScoreItems(nextScores);
    setDarkCreate(
      '全文不得出现投标人名称、人员姓名、特定标识；统一使用“投标人”“项目负责人”等称谓。',
    );
    setDarkLayout(
      '统一字体、字号与行距；禁止彩色标识与企业 Logo；页眉页脚不得含单位信息。',
    );
    setExtracted(true);
    setEditing('overview');
  };

  const runParse = async (opts: {
    kind: 'original' | 'md';
    file: File;
    sourceId?: string;
  }) => {
    const id = projectId || routeId;
    if (!id) {
      message.error('项目尚未创建完成，请稍后重试');
      return;
    }
    setRecognizing(true);
    setParseError(null);
    setJobStatus('uploading');
    setExtracted(false);
    try {
      let sid = opts.sourceId;
      if (!sid) {
        const uploaded = await uploadProjectSource(id, opts.kind, opts.file);
        sid = uploaded.id;
        setSourceFileId(uploaded.id);
        setSourceKind(opts.kind);
        setFileName(uploaded.original_name);
      }
      const mode = opts.kind === 'md' ? 'markdown' : 'mineru';
      setJobStatus('pending');
      const started = await startProjectParse(id, { mode, source_file_id: sid });
      setJobStatus(started.parse_status || 'running');
      const job = await pollJobUntilDone(started.job_id, {
        intervalMs: 800,
        timeoutMs: 12 * 60 * 1000,
      });
      setJobStatus(job.status);
      if (job.status === 'failed') {
        const err =
          job.error ||
          '解析失败。可改用 Markdown 上传或下方手动补录，不会堵死流程。';
        setParseError(err);
        message.warning(err);
        return;
      }
      const result = await getParseResult(id);
      applyParseResult(result, opts.file.name);
      message.success(opts.kind === 'md' ? 'Markdown 解析完成' : '解析完成');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '解析失败';
      setParseError(msg);
      setJobStatus('failed');
      message.error(msg);
    } finally {
      setRecognizing(false);
    }
  };

  const onUpload = (file: File) => {
    if (file.size > 200 * 1024 * 1024) {
      message.error('单文件最大 200MB');
      return Upload.LIST_IGNORE;
    }
    const ext = file.name.toLowerCase().split('.').pop() || '';
    const kind: 'original' | 'md' =
      ext === 'md' || ext === 'markdown' || ext === 'txt' ? 'md' : 'original';
    setFileName(file.name);
    setSourceKind(kind);
    setSourceFileId(null);
    setExtracted(false);
    setParseError(null);
    void runParse({ kind, file });
    return false;
  };

  const runRecognize = () => {
    if (!fileName) {
      message.warning('请先上传招标文件或 Markdown');
      return;
    }
    message.info('请重新选择文件以上传并解析');
  };

  const selectBiz = (key: BizKey) => {
    setBizKey(key);
  };

  const extractField = (field: string) => {
    if (!extracted) {
      message.warning('请先完成解析，或手动编辑补录');
      return;
    }
    message.info(`${field}可在右侧编辑区手动修改`);
  };

  const saveManualPatch = async () => {
    const id = projectId || routeId;
    if (!id) {
      message.error('项目尚未创建完成');
      return;
    }
    if (!overview.trim()) {
      message.error('请至少填写工程概况');
      return;
    }
    setSavingManual(true);
    try {
      const scoresPayload = scoreItems
        .filter((s) => s.name.trim() || (s.detail || '').trim())
        .map((s) => ({
          id: s.id,
          name: s.name.trim() || (s.detail || '').trim().split('\n')[0] || '未命名评分项',
          points: s.points ?? null,
          detail: (s.detail || '').trim(),
          source: s.source || 'manual',
        }));
      await patchParseResult(id, {
        overview: { title: title.trim() || '未命名方案', summary: overview.trim() },
        scores: scoresPayload,
        quality: { source: 'manual' },
        markdown_text: overview.trim(),
      });
      setExtracted(true);
      setParseError(null);
      setJobStatus('manual');
      message.success('已保存手动补录');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '保存失败';
      message.error(msg);
    } finally {
      setSavingManual(false);
    }
  };

  const goNext = async () => {
    if (!bizKey) {
      message.error('请选择方案类型');
      return;
    }
    if (!title.trim()) {
      message.error('请填写方案名称');
      return;
    }
    if (!extracted || !overview.trim()) {
      message.error('请先完成解析或手动补录工程概况');
      return;
    }
    const id = projectId || routeId;
    if (!id) {
      message.error('项目尚未创建完成，请稍后重试');
      return;
    }
    const scoresPayload = scoreItems
      .filter((s) => s.name.trim() || (s.detail || '').trim())
      .map((s) => ({
        id: s.id,
        name: s.name.trim() || (s.detail || '').trim().split('\n')[0] || '未命名评分项',
        points: s.points ?? null,
        detail: (s.detail || '').trim(),
        source: s.source || 'manual',
      }));
    try {
      await updateProject(id, {
        title: title.trim(),
        biz_type: bizKey,
      });
      // 进入下一步前落盘评分项，避免仅本地编辑未 PATCH
      await patchParseResult(id, {
        overview: { title: title.trim(), summary: overview.trim() },
        scores: scoresPayload,
        quality: { source: 'manual' },
        markdown_text: overview.trim(),
      });
      try {
        await confirmParseResult(id);
      } catch (err) {
        // 40041：评分为空须二次确认
        if (err instanceof ApiError && err.code === 40041) {
          const ok = await new Promise<boolean>((resolve) => {
            Modal.confirm({
              title: '评分标准为空',
              content: '确认按自建目录写作？系统将记录此次确认。',
              okText: '确认继续',
              cancelText: '返回补录',
              onOk: () => resolve(true),
              onCancel: () => resolve(false),
            });
          });
          if (!ok) return;
          await confirmParseResult(id, { acknowledge_empty_scores: true });
        } else {
          throw err;
        }
      }
      navigate(`/bids/${id}/plan`);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '保存项目失败';
      message.error(msg);
    }
  };

  return (
    <WritingShell
      step="extract"
      bidId={bidId}
      reached="extract"
      footer={
        <WritingFooterBar
          center={
            <Space>
              <Button
                icon={<ReloadOutlined />}
                disabled={!fileName || creating}
                loading={recognizing}
                onClick={() => runRecognize()}
              >
                重编
              </Button>
              <Button loading={savingManual} disabled={creating || !overview.trim()} onClick={() => void saveManualPatch()}>
                保存补录
              </Button>
              <Button type="primary" size="large" loading={creating || recognizing} onClick={() => void goNext()}>
                生成项目规划
              </Button>
            </Space>
          }
        />
      }
    >
      <div className={`writing-split extract-layout ${editing ? 'has-editor-aside' : ''}`}>
        <div className="writing-split-main writing-page writing-entry">
          <section className="wc-block">
            <SectionBar title="服务配置" />
            <div className="svc-config">
              <div className="svc-config-group">
                <div className="svc-config-label">提取方式</div>
                <div className="svc-config-row is-extract">
                  {extractModes.map((item) => (
                    <button
                      key={item.key}
                      type="button"
                      className={`svc-card ${extractMode === item.key ? 'is-active' : ''}`}
                      onClick={() => setExtractMode(item.key)}
                    >
                      {extractMode === item.key ? (
                        <span className="svc-card-check">
                          <CheckOutlined />
                        </span>
                      ) : null}
                      <span className="svc-card-head">
                        <span className="svc-card-icon">{item.icon}</span>
                        <span className="svc-card-title">{item.title}</span>
                      </span>
                      <span className="svc-card-desc">{item.desc}</span>
                    </button>
                  ))}
                </div>
              </div>
              <div className="svc-config-group">
                <div className="svc-config-label">模型</div>
                <div className="svc-config-row is-model">
                  {modelOptions.map((item) => (
                    <button
                      key={item.key}
                      type="button"
                      className={`svc-card ${model === item.key ? 'is-active' : ''}`}
                      onClick={() => setModel(item.key)}
                    >
                      {model === item.key ? (
                        <span className="svc-card-check">
                          <CheckOutlined />
                        </span>
                      ) : null}
                      <span className="svc-card-head">
                        <span className="svc-card-icon">{item.icon}</span>
                        <span className="svc-card-title">{item.title}</span>
                      </span>
                      <span className="svc-card-desc">{item.desc}</span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </section>

          <section className="wc-block">
            <SectionBar title="招标文件" />
            {parseError ? (
              <Alert
                type="warning"
                showIcon
                style={{ marginBottom: 12 }}
                message="解析未成功"
                description={`${parseError} 可改传 Markdown（.md），或直接编辑工程概况后点「保存补录」。`}
              />
            ) : null}
            {jobStatus && !parseError ? (
              <Alert
                type={jobStatus === 'succeeded' || jobStatus === 'manual' ? 'success' : 'info'}
                showIcon
                style={{ marginBottom: 12 }}
                message={
                  recognizing
                    ? `解析进行中（${jobStatus}）…`
                    : jobStatus === 'succeeded'
                      ? '解析已完成'
                      : jobStatus === 'manual'
                        ? '已保存手动补录'
                        : `状态：${jobStatus}`
                }
              />
            ) : null}
            <Upload.Dragger
              accept=".pdf,.doc,.docx,.md,.markdown,.txt"
              maxCount={1}
              beforeUpload={onUpload}
              showUploadList={false}
              className="wc-upload-area wc-upload-area--entry"
              disabled={recognizing || creating}
            >
              {fileName ? (
                <div className="wc-upload-file">
                  <FileWordOutlined style={{ fontSize: 36, color: '#3E7BFA' }} />
                  <div>{fileName}</div>
                  <div className="wc-upload-tip">
                    {sourceKind === 'md' ? 'Markdown 源' : '原件'}
                    {sourceFileId ? ` · ${sourceFileId.slice(0, 8)}` : ''}
                    （点击或拖拽可更换）
                  </div>
                </div>
              ) : (
                <>
                  <p className="ant-upload-drag-icon">
                    <InboxOutlined />
                  </p>
                  <p className="ant-upload-text">上传招标原件或 Markdown</p>
                  <p className="ant-upload-hint">
                    支持 PDF / DOC / DOCX / MD，单文件 ≤200MB；MinerU 失败时可改传 MD 或手动补录
                  </p>
                </>
              )}
            </Upload.Dragger>
          </section>

          <section className="wc-block">
            <SectionBar
              title="方案类型"
              extra={
                <Button
                  type="link"
                  size="small"
                  loading={recognizing}
                  disabled={!fileName}
                  onClick={() => runRecognize()}
                >
                  智能识别
                </Button>
              }
            />
            <div className="biz-type-row extract-biz-row">
              {bizOptions.map((item) => {
                const active = bizKey === item.key;
                return (
                  <button
                    key={item.key}
                    type="button"
                    className={`biz-type-card ${active ? 'is-active' : ''}`}
                    onClick={() => selectBiz(item.key)}
                  >
                    {item.label}
                  </button>
                );
              })}
            </div>
          </section>

          <section className="wc-block">
            <SectionBar title="方案名称" />
            <Input
              size="large"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="请输入方案名称"
              maxLength={50}
              showCount
            />
            <div style={{ marginTop: 12 }}>
              <div style={{ marginBottom: 6, color: 'var(--color-text-secondary)', fontSize: 13 }}>
                引用知识库
              </div>
              <Select
                mode="multiple"
                allowClear
                style={{ width: '100%' }}
                placeholder="选择写作时优先引用的资料"
                value={knowledgeIds}
                loading={savingKnowledge}
                options={knowledgeOptions.map((it) => ({
                  value: it.id,
                  label: it.scope === 'system' ? `${it.title}（内置）` : it.title,
                }))}
                onChange={(ids: string[]) => {
                  const id = projectId || routeId;
                  if (!id) return;
                  setKnowledgeIds(ids);
                  void (async () => {
                    setSavingKnowledge(true);
                    try {
                      const updated = await updateProject(id, { knowledge_ids: ids });
                      setKnowledgeIds(updated.knowledge_ids ?? ids);
                    } catch (err) {
                      message.error(err instanceof ApiError ? err.message : '保存知识库引用失败');
                    } finally {
                      setSavingKnowledge(false);
                    }
                  })();
                }}
                optionFilterProp="label"
                maxTagCount="responsive"
              />
            </div>
          </section>

          <section className="wc-block">
            <SectionBar title="项目基础信息" />

            <div
              className={`info-card ${editing === 'overview' ? 'is-focused' : ''}`}
              onClick={() => extracted && setEditing('overview')}
            >
              <div className="info-card-head">
                <span>
                  <span className="req">*</span> 工程概况
                </span>
                <Space size={0} onClick={(e) => e.stopPropagation()}>
                  <Button
                    type="link"
                    size="small"
                    icon={<EyeOutlined />}
                    disabled={!extracted}
                    onClick={() => setEditing('overview')}
                  >
                    查看
                  </Button>
                  <Button
                    type="link"
                    size="small"
                    icon={<FileSearchOutlined />}
                    onClick={() => extractField('工程概况')}
                  >
                    从招标文件提取
                  </Button>
                </Space>
              </div>
              <div className="info-card-body pre">
                {overview || '暂无内容，请从招标文件提取'}
              </div>
            </div>

            <div
              className={`info-card ${editing === 'boq' ? 'is-focused' : ''}`}
              onClick={() => extracted && setEditing('boq')}
            >
              <div className="info-card-head">
                <span>
                  <span className="req">*</span> 工程量清单
                </span>
                <Space size={0} onClick={(e) => e.stopPropagation()}>
                  <Button
                    type="link"
                    size="small"
                    icon={<EyeOutlined />}
                    disabled={!extracted}
                    onClick={() => setEditing('boq')}
                  >
                    查看
                  </Button>
                  <Button
                    type="link"
                    size="small"
                    icon={<FileSearchOutlined />}
                    onClick={() => extractField('工程量清单')}
                  >
                    从招标文件提取
                  </Button>
                  <Button
                    type="link"
                    size="small"
                    icon={<UploadOutlined />}
                    onClick={() => message.info('请上传清单附件（演示）')}
                  >
                    从附件提取
                  </Button>
                </Space>
              </div>
              <pre className="info-card-body pre">
                {boq || '暂无内容，请从招标文件或附件提取'}
              </pre>
            </div>
          </section>

          <section className="wc-block">
            <div className="info-card info-card--upload">
              <div className="info-card-head">
                <span>工程图纸</span>
                <Button type="link" size="small" icon={<EyeOutlined />}>
                  查看
                </Button>
              </div>
              <Upload.Dragger
                multiple
                accept=".png,.jpg,.jpeg,.pdf"
                beforeUpload={() => {
                  message.success('已加入图纸队列（演示）');
                  return false;
                }}
                showUploadList={false}
                className="wc-upload-area compact"
              >
                <p className="ant-upload-drag-icon">
                  <CloudUploadOutlined />
                </p>
                <p className="ant-upload-text">点击上传，或将附件拖拽至此区域</p>
                <p className="ant-upload-hint">
                  单次可直接上传解析图片数 50 个，支持 .png / .jpg / .jpeg，总大小不超过
                  100MB，单个文件不超过 30MB；或上传 1 个 PDF（≤100MB）
                </p>
              </Upload.Dragger>
            </div>
          </section>

          <section className="wc-block">
            <SectionBar
              title="技术标目录依据"
              extra={
                <div className="basis-tabs">
                  {basisModes.map((m) => (
                    <button
                      key={m}
                      type="button"
                      className={`basis-tab ${basis === m ? 'is-active' : ''}`}
                      onClick={() => {
                        setBasis(m);
                        if (extracted) setEditing('basis');
                      }}
                    >
                      {basis === m ? <CheckOutlined className="basis-tab-check" /> : null}
                      {m}
                    </button>
                  ))}
                </div>
              }
            />
            <div
              className={`info-card ${editing === 'basis' ? 'is-focused' : ''}`}
              onClick={() => extracted && setEditing('basis')}
            >
              <div className="info-card-head">
                <span>
                  <span className="req">*</span> {basis}
                </span>
                <Space size={0} onClick={(e) => e.stopPropagation()}>
                  <Button
                    type="link"
                    size="small"
                    icon={<EyeOutlined />}
                    disabled={!extracted}
                    onClick={() => setEditing('basis')}
                  >
                    查看
                  </Button>
                  <Button
                    type="link"
                    size="small"
                    icon={<FileSearchOutlined />}
                    onClick={() => extractField(basis)}
                  >
                    从招标文件提取
                  </Button>
                </Space>
              </div>
              <pre className="info-card-body pre">
                {extracted ? basisBody : '暂无内容，请从招标文件提取'}
              </pre>
            </div>
          </section>

          <section className="wc-block">
            <SectionBar title="暗标要求" />
            <div className="dark-list">
              <button
                type="button"
                className={`dark-row ${editing === 'darkCreate' ? 'is-active' : ''}`}
                onClick={() => setEditing('darkCreate')}
              >
                <span>暗标创作要求</span>
                <span className="dark-row-action">
                  <EyeOutlined /> 查看
                </span>
              </button>
              <button
                type="button"
                className={`dark-row ${editing === 'darkLayout' ? 'is-active' : ''}`}
                onClick={() => setEditing('darkLayout')}
              >
                <span>暗标排版要求</span>
                <span className="dark-row-action">
                  <EyeOutlined /> 查看
                </span>
              </button>
            </div>
          </section>
        </div>

        {editing ? (
          <aside className="writing-split-aside">
            <div className="aside-editor-head">
              <strong>{editorTitle}</strong>
              <Space>
                {editingScoreTable ? (
                  <Button
                    type="link"
                    size="small"
                    onClick={() => setScoreItems((prev) => [...prev, emptyScoreItem()])}
                  >
                    新增评分项
                  </Button>
                ) : (
                  <span className="meta">{editorValue.length}/8000</span>
                )}
                <Button type="text" size="small" onClick={() => setEditing(null)}>
                  ×
                </Button>
              </Space>
            </div>
            {editingScoreTable ? (
              <div className="aside-editor-body" style={{ padding: 12, overflow: 'auto' }}>
                <Table
                  size="small"
                  pagination={false}
                  rowKey="id"
                  dataSource={scoreItems}
                  locale={{ emptyText: '暂无评分项，可新增或粘贴招文评分段落后自动拆分' }}
                  columns={[
                    {
                      title: '名称',
                      dataIndex: 'name',
                      render: (_: unknown, row: ScoreItem) => (
                        <Input
                          value={row.name}
                          placeholder="评分项名称"
                          onChange={(e) =>
                            setScoreItems((prev) =>
                              prev.map((it) =>
                                it.id === row.id ? { ...it, name: e.target.value } : it,
                              ),
                            )
                          }
                        />
                      ),
                    },
                    {
                      title: '分值',
                      dataIndex: 'points',
                      width: 88,
                      render: (_: unknown, row: ScoreItem) => (
                        <InputNumber
                          value={typeof row.points === 'number' ? row.points : undefined}
                          min={0}
                          max={100}
                          style={{ width: '100%' }}
                          onChange={(v) =>
                            setScoreItems((prev) =>
                              prev.map((it) =>
                                it.id === row.id ? { ...it, points: v ?? null } : it,
                              ),
                            )
                          }
                        />
                      ),
                    },
                    {
                      title: '细则',
                      dataIndex: 'detail',
                      render: (_: unknown, row: ScoreItem) => (
                        <Input.TextArea
                          value={row.detail || ''}
                          autoSize={{ minRows: 1, maxRows: 4 }}
                          placeholder="评分细则"
                          onChange={(e) =>
                            setScoreItems((prev) =>
                              prev.map((it) =>
                                it.id === row.id ? { ...it, detail: e.target.value } : it,
                              ),
                            )
                          }
                        />
                      ),
                    },
                    {
                      title: '',
                      width: 48,
                      render: (_: unknown, row: ScoreItem) => (
                        <Button
                          type="link"
                          size="small"
                          danger
                          onClick={() =>
                            setScoreItems((prev) => prev.filter((it) => it.id !== row.id))
                          }
                        >
                          删
                        </Button>
                      ),
                    },
                  ]}
                />
                <Input.TextArea
                  style={{ marginTop: 12 }}
                  rows={3}
                  placeholder="也可粘贴整段评分标准文本，失焦后自动拆项"
                  onBlur={(e) => {
                    const v = e.target.value.trim();
                    if (!v) return;
                    setScoreItems(parseScoreTextToItems(v));
                    e.target.value = '';
                  }}
                />
              </div>
            ) : (
              <Input.TextArea
                value={editorValue}
                onChange={(e) => setEditorValue(e.target.value)}
                maxLength={8000}
                placeholder={`请填写或编辑${editorTitle}`}
                className="aside-editor-body"
              />
            )}
          </aside>
        ) : null}
      </div>
    </WritingShell>
  );
}
