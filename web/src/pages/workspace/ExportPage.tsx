import {
  Alert,
  Button,
  Form,
  Input,
  InputNumber,
  Radio,
  Select,
  Switch,
  Table,
  Typography,
  message,
} from 'antd';
import { useCallback, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ApiError,
  confirmWrite,
  createAuditFromWriting,
  downloadExportFile,
  pollExportUntilDone,
  startProjectExport,
  waitJobTerminalViaSse,
} from '../../api/client';
import { StickyActions } from '../../components/StickyActions';
import { WorkspaceHeader } from '../../components/WorkspaceHeader';

type HistoryRow = {
  key: string;
  time: string;
  template: string;
  name: string;
  exportId: string;
  status: string;
};

export function ExportPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const [exporting, setExporting] = useState(false);
  const [startingAudit, setStartingAudit] = useState(false);
  const [blindMode, setBlindMode] = useState(false);
  const [history, setHistory] = useState<HistoryRow[]>([]);

  const startExport = useCallback(async () => {
    if (!id) return;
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
        blind_mode: blindMode,
      });
      message.info('正在生成 DOCX，请稍候…');
      try {
        await waitJobTerminalViaSse(jobId);
      } catch {
        /* 回退轮询导出记录 */
      }
      const result = await pollExportUntilDone(exportId);
      if (result.status === 'failed') {
        message.error(result.error || '导出失败');
        return;
      }
      const stamp = new Date().toLocaleString('zh-CN', { hour12: false });
      setHistory((prev) => [
        {
          key: exportId,
          time: stamp,
          template: blindMode ? '暗标模板' : '普通模板',
          name: `技术标_${exportId.slice(0, 8)}.docx`,
          exportId,
          status: result.status,
        },
        ...prev,
      ]);
      message.success('导出完成，可点击下载');
    } catch (err) {
      const text = err instanceof ApiError ? err.message : '导出失败';
      message.error(text);
    } finally {
      setExporting(false);
    }
  }, [id, blindMode]);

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

  const onDownload = useCallback(async (row: HistoryRow) => {
    try {
      await downloadExportFile(row.exportId, row.name);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '下载失败');
    }
  }, []);

  return (
    <div className="workspace-page">
      <WorkspaceHeader bidId={id} current="export" reached="export" />

      <div className="workspace-body">
        <div className="split-40-60">
          <div className="card panel">
            <div className="section-title" style={{ marginBottom: 16 }}>
              导出配置
            </div>
            <Form
              layout="vertical"
              initialValues={{
                format: 'docx',
                template: '普通模板',
                font_cn: '宋体',
                font_size: 14,
                line_height: '1.5',
                include_static_toc: false,
                header_on: false,
              }}
            >
              <Form.Item name="format" label="格式">
                <Radio.Group>
                  <Radio value="docx">DOCX</Radio>
                  <Radio value="pdf" disabled>
                    PDF（即将推出）
                  </Radio>
                </Radio.Group>
              </Form.Item>
              <Form.Item name="template" label="样式模板">
                <Select options={[{ value: '普通模板', label: '普通模板' }]} disabled />
              </Form.Item>
              <Alert
                type="info"
                showIcon
                style={{ marginBottom: 16 }}
                message="当前导出按目录层级生成 Word 标题，正文取自已保存章节 Markdown（空段以标题占位）。"
              />
              <div className="form-grid-2">
                <Form.Item name="font_cn" label="中文字体">
                  <Select
                    disabled
                    options={['宋体', '黑体', '仿宋', '楷体'].map((v) => ({ value: v, label: v }))}
                  />
                </Form.Item>
                <Form.Item name="font_size" label="字号">
                  <Select disabled options={[12, 14, 16].map((v) => ({ value: v, label: String(v) }))} />
                </Form.Item>
                <Form.Item name="line_height" label="行距">
                  <Select
                    disabled
                    options={[
                      { value: '1.5', label: '1.5 倍' },
                      { value: 'fixed', label: '固定值' },
                    ]}
                  />
                </Form.Item>
                <Form.Item name="margin" label="页边距(mm)">
                  <InputNumber min={10} max={40} defaultValue={25} style={{ width: '100%' }} disabled />
                </Form.Item>
              </div>
              <Form.Item name="header_on" label="页眉页脚" valuePropName="checked">
                <Switch disabled />
              </Form.Item>
              <Form.Item name="header_text">
                <Input placeholder="页眉文案" disabled />
              </Form.Item>
              <Form.Item name="include_static_toc" label="静态目录页" valuePropName="checked">
                <Switch disabled />
              </Form.Item>

              <Form.Item label="暗标模式" tooltip="隐藏主标题中的项目名并弱化正文中的企业称谓">
                <Switch checked={blindMode} onChange={setBlindMode} />
              </Form.Item>

              <Button type="primary" block style={{ marginTop: 24 }} loading={exporting} onClick={startExport}>
                开始导出
              </Button>
            </Form>
          </div>

          <div className="card panel">
            <div className="section-title" style={{ marginBottom: 16 }}>
              预览
            </div>
            <div className="export-preview">
              <div className="export-preview-page">
                <Typography.Title level={4}>封面</Typography.Title>
                <Typography.Paragraph>导出文件将使用项目标题作为文档主标题。</Typography.Paragraph>
              </div>
              <div className="export-preview-page">
                <Typography.Title level={5}>目录与正文</Typography.Title>
                <Typography.Paragraph type="secondary">
                  按已确认目录顺序输出各级标题；有正文的叶子章节追加段落。
                </Typography.Paragraph>
              </div>
            </div>

            <div className="section-title" style={{ margin: '24px 0 12px' }}>
              导出历史（本次会话）
            </div>
            <Table
              size="small"
              pagination={false}
              rowKey="key"
              locale={{ emptyText: '尚无导出记录' }}
              dataSource={history}
              columns={[
                { title: '时间', dataIndex: 'time', width: 160 },
                { title: '模板', dataIndex: 'template', width: 120 },
                { title: '文件', dataIndex: 'name' },
                {
                  title: '操作',
                  width: 80,
                  render: (_value, row) => (
                    <Button type="link" style={{ padding: 0 }} onClick={() => onDownload(row)}>
                      下载
                    </Button>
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
