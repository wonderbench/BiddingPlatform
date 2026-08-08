import {
  Alert,
  Button,
  Checkbox,
  Collapse,
  Form,
  Input,
  InputNumber,
  Select,
  Switch,
  Table,
  Typography,
  message,
} from 'antd';
import { useCallback, useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ApiError,
  confirmWrite,
  createAuditFromWriting,
  downloadExportFile,
  fetchProject,
  getExportPreflight,
  getExportPrefs,
  listProjectExports,
  pollExportUntilDone,
  startProjectExport,
  updateExportPrefs,
  waitJobTerminalViaSse,
  type ExportOptions,
  type ExportPreflightPublic,
  type ExportProfile,
  type ExportPublic,
} from '../../api/client';
import { StickyActions } from '../../components/StickyActions';
import { WorkspaceHeader } from '../../components/WorkspaceHeader';
import styles from './ExportPage.module.css';

const PROFILE_META: Record<
  ExportProfile,
  { title: string; desc: string; defaults: ExportOptions }
> = {
  normal: {
    title: '普通明标',
    desc: '标准标题层级、目录与页码',
    defaults: {
      profile: 'normal',
      font_cn: '宋体',
      body_font_size_pt: 12,
      line_height: 1.5,
      margin_mm: 25,
      page_numbers: true,
      include_static_toc: true,
      header_text: null,
      blind_mode: false,
    },
  },
  table: {
    title: '表格强化',
    desc: '表头浅底、略收紧正文字号',
    defaults: {
      profile: 'table',
      font_cn: '宋体',
      body_font_size_pt: 10.5,
      line_height: 1.5,
      margin_mm: 25,
      page_numbers: true,
      include_static_toc: true,
      header_text: null,
      blind_mode: false,
    },
  },
  blind: {
    title: '暗标',
    desc: '去企业称谓、清空页眉、统一字体',
    defaults: {
      profile: 'blind',
      font_cn: '宋体',
      body_font_size_pt: 12,
      line_height: 1.5,
      margin_mm: 25,
      page_numbers: true,
      include_static_toc: true,
      header_text: null,
      blind_mode: true,
    },
  },
};

function profileLabel(profile?: string | null, blind?: boolean): string {
  if (profile === 'blind' || blind) return '暗标';
  if (profile === 'table') return '表格强化';
  return '普通明标';
}

export function ExportPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const [exporting, setExporting] = useState(false);
  const [startingAudit, setStartingAudit] = useState(false);
  const [savingPrefs, setSavingPrefs] = useState(false);
  const [options, setOptions] = useState<ExportOptions>(PROFILE_META.normal.defaults);
  const [history, setHistory] = useState<ExportPublic[]>([]);
  const [preflight, setPreflight] = useState<ExportPreflightPublic | null>(null);
  const [projectTitle, setProjectTitle] = useState('');
  const [saveAsPrefs, setSaveAsPrefs] = useState(true);

  const profile = (options.profile ?? 'normal') as ExportProfile;

  const applyProfile = useCallback((next: ExportProfile) => {
    setOptions((prev) => ({
      ...PROFILE_META[next].defaults,
      // 切换预设时保留用户已调的边距/行距等高级项
      margin_mm: prev.margin_mm ?? PROFILE_META[next].defaults.margin_mm,
      line_height: prev.line_height ?? PROFILE_META[next].defaults.line_height,
      page_numbers: prev.page_numbers ?? true,
      include_static_toc:
        next === 'blind'
          ? PROFILE_META.blind.defaults.include_static_toc
          : (prev.include_static_toc ?? true),
    }));
  }, []);

  const reloadMeta = useCallback(async () => {
    if (!id) return;
    // 分项加载，避免单接口失败拖垮整页并连弹多条相同 toast
    const errors: string[] = [];
    try {
      const prefs = await getExportPrefs(id);
      setOptions({ ...PROFILE_META.normal.defaults, ...prefs.options });
    } catch (err) {
      errors.push(err instanceof ApiError ? err.message : '加载导出偏好失败');
    }
    try {
      const list = await listProjectExports(id);
      setHistory(list.items);
    } catch (err) {
      errors.push(err instanceof ApiError ? err.message : '加载导出历史失败');
    }
    try {
      const gate = await getExportPreflight(id);
      setPreflight(gate);
    } catch (err) {
      errors.push(err instanceof ApiError ? err.message : '加载导出预检失败');
    }
    try {
      const project = await fetchProject(id);
      setProjectTitle(project.title || '');
    } catch (err) {
      errors.push(err instanceof ApiError ? err.message : '加载项目失败');
    }
    if (errors.length) {
      message.error(errors[0]);
    }
  }, [id]);

  useEffect(() => {
    void reloadMeta().catch((err) => {
      message.error(err instanceof ApiError ? err.message : '加载导出信息失败');
    });
  }, [reloadMeta]);

  const startExport = useCallback(async () => {
    if (!id) return;
    if (preflight && !preflight.can_export) {
      message.warning('请先完成目录与至少一个章节正文');
      return;
    }
    setExporting(true);
    try {
      try {
        await confirmWrite(id);
      } catch (err) {
        if (err instanceof ApiError && err.code !== 40062) {
          throw err;
        }
      }
      const { export_id: exportId, job_id: jobId } = await startProjectExport(id, {
        options,
        blind_mode: Boolean(options.blind_mode || options.profile === 'blind'),
        save_as_prefs: saveAsPrefs,
      });
      message.info('正在生成 DOCX…');
      try {
        await waitJobTerminalViaSse(jobId);
      } catch {
        /* 回退轮询 */
      }
      const result = await pollExportUntilDone(exportId);
      if (result.status === 'failed') {
        message.error(result.error || '导出失败');
        return;
      }
      message.success('导出完成，可点击下载');
      const list = await listProjectExports(id);
      setHistory(list.items);
      const gate = await getExportPreflight(id);
      setPreflight(gate);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '导出失败');
    } finally {
      setExporting(false);
    }
  }, [id, options, preflight, saveAsPrefs]);

  const savePrefsOnly = useCallback(async () => {
    if (!id) return;
    setSavingPrefs(true);
    try {
      const saved = await updateExportPrefs(id, options);
      setOptions({ ...PROFILE_META.normal.defaults, ...saved.options });
      message.success('已保存导出偏好');
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '保存失败');
    } finally {
      setSavingPrefs(false);
    }
  }, [id, options]);

  const startAudit = useCallback(async () => {
    if (!id) return;
    setStartingAudit(true);
    try {
      const created = await createAuditFromWriting(id);
      message.success('已发起质检，正在跳转…');
      navigate(`/audit?id=${encodeURIComponent(created.id)}`);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '发起质检失败');
    } finally {
      setStartingAudit(false);
    }
  }, [id, navigate]);

  const onDownload = useCallback(async (row: ExportPublic) => {
    try {
      await downloadExportFile(row.id, `${projectTitle || '投标文件'}.docx`);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '下载失败');
    }
  }, [projectTitle]);

  const patchOptions = (patch: Partial<ExportOptions>) => {
    setOptions((prev) => ({ ...prev, ...patch }));
  };

  return (
    <div className="workspace-page">
      <WorkspaceHeader bidId={id} current="export" reached="export" />

      <div className="workspace-body">
        <div className="split-40-60">
          <div className={`card panel ${styles.configPanel}`}>
            <div className="section-title" style={{ marginBottom: 16 }}>
              导出配置
            </div>

            <div className={styles.presetGrid}>
              {(Object.keys(PROFILE_META) as ExportProfile[]).map((key) => {
                const meta = PROFILE_META[key];
                const active = profile === key;
                return (
                  <button
                    key={key}
                    type="button"
                    className={`${styles.presetCard} ${active ? styles.presetCardActive : ''}`}
                    onClick={() => applyProfile(key)}
                  >
                    <div className={styles.presetTitle}>{meta.title}</div>
                    <div className={styles.presetDesc}>{meta.desc}</div>
                  </button>
                );
              })}
            </div>

            {preflight ? (
              <div className={styles.checkList}>
                <Typography.Text strong>导出前检查</Typography.Text>
                <ul style={{ margin: '8px 0 0', paddingLeft: 18 }}>
                  {preflight.checks.map((c) => (
                    <li key={c.id}>
                      <Typography.Text type={c.ok ? undefined : 'danger'}>
                        {c.ok ? '✓' : '✗'} {c.message}
                      </Typography.Text>
                    </li>
                  ))}
                </ul>
                {profile === 'blind' && (preflight.blind_hits?.length ?? 0) > 0 ? (
                  <div className={styles.blindHits}>
                    暗标提示：正文/目录仍可能含「{(preflight.blind_hits ?? []).slice(0, 5).join('、')}」
                    {(preflight.blind_hits?.length ?? 0) > 5 ? '…' : ''}，导出会尝试隐去企业称谓。
                  </div>
                ) : null}
              </div>
            ) : null}

            <Collapse
              size="small"
              items={[
                {
                  key: 'advanced',
                  label: '高级排版',
                  children: (
                    <Form layout="vertical" size="small">
                      <div className="form-grid-2">
                        <Form.Item label="中文字体">
                          <Select
                            value={options.font_cn ?? '宋体'}
                            disabled={profile === 'blind'}
                            options={['宋体', '黑体', '仿宋', '楷体'].map((v) => ({
                              value: v,
                              label: v,
                            }))}
                            onChange={(font_cn) => patchOptions({ font_cn })}
                          />
                        </Form.Item>
                        <Form.Item label="正文字号(pt)">
                          <Select
                            value={options.body_font_size_pt ?? 12}
                            disabled={profile === 'blind'}
                            options={[10.5, 12, 14, 16].map((v) => ({
                              value: v,
                              label: String(v),
                            }))}
                            onChange={(body_font_size_pt) => patchOptions({ body_font_size_pt })}
                          />
                        </Form.Item>
                        <Form.Item label="行距">
                          <Select
                            value={options.line_height ?? 1.5}
                            options={[
                              { value: 1.5, label: '1.5 倍' },
                              { value: 1.0, label: '单倍' },
                              { value: 2.0, label: '2 倍' },
                            ]}
                            onChange={(line_height) => patchOptions({ line_height })}
                          />
                        </Form.Item>
                        <Form.Item label="页边距(mm)">
                          <InputNumber
                            min={10}
                            max={40}
                            style={{ width: '100%' }}
                            value={options.margin_mm ?? 25}
                            onChange={(v) => patchOptions({ margin_mm: Number(v) || 25 })}
                          />
                        </Form.Item>
                      </div>
                      <Form.Item label="页码">
                        <Switch
                          checked={options.page_numbers !== false}
                          onChange={(page_numbers) => patchOptions({ page_numbers })}
                        />
                      </Form.Item>
                      <Form.Item label="静态目录页">
                        <Switch
                          checked={options.include_static_toc !== false}
                          onChange={(include_static_toc) => patchOptions({ include_static_toc })}
                        />
                      </Form.Item>
                      <Form.Item label="页眉文案">
                        <Input
                          placeholder={profile === 'blind' ? '暗标模式已禁用页眉' : '可选'}
                          disabled={profile === 'blind'}
                          value={options.header_text ?? ''}
                          onChange={(e) =>
                            patchOptions({ header_text: e.target.value || null })
                          }
                        />
                      </Form.Item>
                    </Form>
                  ),
                },
              ]}
            />

            <div className={styles.configActions}>
              <Checkbox
                checked={saveAsPrefs}
                onChange={(e) => setSaveAsPrefs(e.target.checked)}
              >
                导出时保存为项目偏好
              </Checkbox>

              <Button
                type="primary"
                block
                style={{ marginTop: 16 }}
                loading={exporting}
                disabled={Boolean(preflight && !preflight.can_export)}
                onClick={() => void startExport()}
              >
                开始导出
              </Button>
              <Button block style={{ marginTop: 8 }} loading={savingPrefs} onClick={() => void savePrefsOnly()}>
                仅保存偏好
              </Button>
            </div>
          </div>

          <div className="card panel">
            <div className="section-title" style={{ marginBottom: 16 }}>
              预览
            </div>
            <div className="export-preview">
              <div className="export-preview-page">
                <Typography.Title level={5}>封面</Typography.Title>
                <Typography.Paragraph>
                  {profile === 'blind' ? '投标文件' : projectTitle || '项目标题'}
                </Typography.Paragraph>
                <Typography.Paragraph type="secondary">
                  {profileLabel(profile)} · {options.font_cn}/{options.body_font_size_pt}pt
                </Typography.Paragraph>
              </div>
              <div className="export-preview-page">
                <Typography.Title level={5}>目录</Typography.Title>
                <Typography.Paragraph type="secondary">
                  {options.include_static_toc === false
                    ? '本次不生成静态目录页'
                    : '按已确认目录输出静态目录'}
                </Typography.Paragraph>
              </div>
              <div className="export-preview-page">
                <Typography.Title level={5}>正文</Typography.Title>
                <Typography.Paragraph type="secondary">
                  叶子章节 Markdown → 段落/列表/表格/图片；页边距 {options.margin_mm}mm
                </Typography.Paragraph>
              </div>
              <div className="export-preview-page">
                <Typography.Title level={5}>页眉页脚</Typography.Title>
                <Typography.Paragraph type="secondary">
                  {profile === 'blind'
                    ? '暗标：无页眉文案'
                    : options.header_text
                      ? `页眉：${options.header_text}`
                      : '无页眉'}
                  {' · '}
                  {options.page_numbers === false ? '无页码' : '页脚页码'}
                </Typography.Paragraph>
              </div>
            </div>

            {preflight && !preflight.can_export ? (
              <Alert
                style={{ marginTop: 16 }}
                type="warning"
                showIcon
                message="暂不可导出，请先完成目录与正文"
              />
            ) : null}

            <div className="section-title" style={{ margin: '24px 0 12px' }}>
              导出历史
            </div>
            <Table
              size="small"
              pagination={false}
              rowKey="id"
              locale={{ emptyText: '尚无导出记录' }}
              dataSource={history}
              columns={[
                {
                  title: '时间',
                  dataIndex: 'created_at',
                  width: 170,
                  render: (v: string) =>
                    new Date(v).toLocaleString('zh-CN', { hour12: false }),
                },
                {
                  title: '预设',
                  width: 100,
                  render: (_: unknown, row: ExportPublic) =>
                    profileLabel(row.profile, row.blind_mode),
                },
                {
                  title: '状态',
                  dataIndex: 'status',
                  width: 90,
                },
                {
                  title: '操作',
                  width: 80,
                  render: (_: unknown, row: ExportPublic) =>
                    row.download_ready ? (
                      <Button type="link" style={{ padding: 0 }} onClick={() => void onDownload(row)}>
                        下载
                      </Button>
                    ) : (
                      '—'
                    ),
                },
              ]}
            />
          </div>
        </div>
      </div>

      <StickyActions
        onPrev={() => navigate(`/bids/${id}/write`)}
        right={
          <Button loading={startingAudit} onClick={() => void startAudit()}>
            发起质检
          </Button>
        }
      />
    </div>
  );
}
