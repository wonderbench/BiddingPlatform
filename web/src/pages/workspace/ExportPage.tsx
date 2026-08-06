import {
  Button,
  Checkbox,
  Form,
  Input,
  InputNumber,
  Radio,
  Select,
  Space,
  Switch,
  Table,
  Typography,
  message,
} from 'antd';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { StickyActions } from '../../components/StickyActions';
import { WorkspaceHeader } from '../../components/WorkspaceHeader';

export function ExportPage() {
  const { id = 'bid-001' } = useParams();
  const navigate = useNavigate();
  const [exporting, setExporting] = useState(false);
  const [history, setHistory] = useState([
    {
      key: '1',
      time: '2026-08-01 18:12',
      template: '普通模板',
      name: '道路养护技术标_v1.docx',
    },
  ]);

  const startExport = async () => {
    setExporting(true);
    await new Promise((r) => setTimeout(r, 1200));
    setExporting(false);
    setHistory((prev) => [
      {
        key: String(Date.now()),
        time: new Date().toLocaleString('zh-CN', { hour12: false }),
        template: '普通模板',
        name: `技术标_导出_${Date.now().toString().slice(-4)}.docx`,
      },
      ...prev,
    ]);
    message.success('导出完成');
  };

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
                include_static_toc: true,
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
                <Select options={[{ value: '普通模板', label: '普通模板' }]} />
              </Form.Item>
              <div className="form-grid-2">
                <Form.Item name="font_cn" label="中文字体">
                  <Select options={['宋体', '黑体', '仿宋', '楷体'].map((v) => ({ value: v, label: v }))} />
                </Form.Item>
                <Form.Item name="font_size" label="字号">
                  <Select options={[12, 14, 16].map((v) => ({ value: v, label: String(v) }))} />
                </Form.Item>
                <Form.Item name="line_height" label="行距">
                  <Select
                    options={[
                      { value: '1.5', label: '1.5 倍' },
                      { value: 'fixed', label: '固定值' },
                    ]}
                  />
                </Form.Item>
                <Form.Item name="margin" label="页边距(mm)">
                  <InputNumber min={10} max={40} defaultValue={25} style={{ width: '100%' }} />
                </Form.Item>
              </div>
              <Form.Item name="header_on" label="页眉页脚" valuePropName="checked">
                <Switch />
              </Form.Item>
              <Form.Item name="header_text">
                <Input placeholder="页眉文案" />
              </Form.Item>
              <Form.Item name="include_static_toc" label="静态目录页" valuePropName="checked">
                <Switch />
              </Form.Item>

              <div className="form-section-title">保真检查</div>
              <Space direction="vertical">
                <Checkbox defaultChecked>标题已映射为 Word 大纲级别</Checkbox>
                <Checkbox defaultChecked>中文字体已指定</Checkbox>
                <Checkbox defaultChecked>图片可导出</Checkbox>
                <Checkbox defaultChecked>表格可编辑</Checkbox>
              </Space>

              <Button
                type="primary"
                block
                style={{ marginTop: 24 }}
                loading={exporting}
                onClick={startExport}
              >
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
                <Typography.Paragraph>某市道路综合养护技术服务投标文件</Typography.Paragraph>
              </div>
              <div className="export-preview-page">
                <Typography.Title level={5}>目录</Typography.Title>
                <ol>
                  <li>总体方案 ………………………… 1</li>
                  <li>实施方案 ………………………… 5</li>
                  <li>质量保障 ………………………… 12</li>
                </ol>
              </div>
            </div>

            <div className="section-title" style={{ margin: '24px 0 12px' }}>
              导出历史
            </div>
            <Table
              size="small"
              pagination={false}
              rowKey="key"
              dataSource={history}
              columns={[
                { title: '时间', dataIndex: 'time', width: 160 },
                { title: '模板', dataIndex: 'template', width: 120 },
                { title: '文件', dataIndex: 'name' },
                {
                  title: '操作',
                  width: 80,
                  render: () => (
                    <Button type="link" style={{ padding: 0 }}>
                      下载
                    </Button>
                  ),
                },
              ]}
            />
          </div>
        </div>
      </div>

      <StickyActions onPrev={() => navigate(`/bids/${id}/write`)} />
    </div>
  );
}
