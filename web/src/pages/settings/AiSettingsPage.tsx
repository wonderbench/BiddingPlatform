import {
  Button,
  Drawer,
  Form,
  Input,
  InputNumber,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  message,
} from 'antd';
import { useState } from 'react';
import { ModelSelect } from '../../components/ModelSelect';
import { mockCallLogs, mockProviders } from '../../data/mock';

export function AiSettingsPage() {
  const [providers, setProviders] = useState(mockProviders);
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm();

  return (
    <div className="page">
      <div className="page-toolbar">
        <h1 className="page-title">系统设置</h1>
      </div>

      <div className="card">
        <Tabs
          items={[
            {
              key: 'providers',
              label: '模型提供商',
              children: (
                <>
                  <div style={{ marginBottom: 16, textAlign: 'right' }}>
                    <Button type="primary" onClick={() => setOpen(true)}>
                      新建提供商
                    </Button>
                  </div>
                  <Table
                    rowKey="id"
                    pagination={false}
                    dataSource={providers}
                    columns={[
                      { title: '名称', dataIndex: 'name' },
                      { title: '协议', dataIndex: 'protocol' },
                      { title: 'Base URL', dataIndex: 'baseUrl', ellipsis: true },
                      {
                        title: '型号',
                        dataIndex: 'models',
                        render: (models: { label: string }[]) =>
                          models.map((m) => (
                            <Tag key={m.label}>{m.label}</Tag>
                          )),
                      },
                      {
                        title: '启用',
                        dataIndex: 'enabled',
                        width: 90,
                        render: (v: boolean, row) => (
                          <Switch
                            checked={v}
                            onChange={(checked) =>
                              setProviders((prev) =>
                                prev.map((p) =>
                                  p.id === row.id ? { ...p, enabled: checked } : p,
                                ),
                              )
                            }
                          />
                        ),
                      },
                      {
                        title: '操作',
                        width: 160,
                        render: () => (
                          <Space>
                            <Button
                              type="link"
                              style={{ padding: 0 }}
                              onClick={() => message.success('连接成功')}
                            >
                              测试连接
                            </Button>
                            <Button type="link" style={{ padding: 0 }}>
                              编辑
                            </Button>
                          </Space>
                        ),
                      },
                    ]}
                  />
                </>
              ),
            },
            {
              key: 'mineru',
              label: 'MinerU',
              children: (
                <Form
                  layout="vertical"
                  style={{ maxWidth: 480 }}
                  initialValues={{ model_version: 'pipeline', poll: 3, timeout: 600 }}
                >
                  <Form.Item name="token" label="API Token">
                    <Input.Password placeholder="••••••••" />
                  </Form.Item>
                  <Form.Item name="model_version" label="默认 model_version">
                    <Input placeholder="vlm / pipeline" />
                  </Form.Item>
                  <Form.Item name="poll" label="轮询间隔(秒)">
                    <InputNumber min={1} style={{ width: '100%' }} />
                  </Form.Item>
                  <Form.Item name="timeout" label="超时(秒)">
                    <InputNumber min={30} style={{ width: '100%' }} />
                  </Form.Item>
                  <Space>
                    <Button type="primary" onClick={() => message.success('已保存')}>
                      保存
                    </Button>
                    <Button onClick={() => message.success('连通正常')}>连通性检查</Button>
                  </Space>
                </Form>
              ),
            },
            {
              key: 'defaults',
              label: '默认模型',
              children: (
                <Form
                  layout="vertical"
                  style={{ maxWidth: 480 }}
                  initialValues={{
                    plan: 'p1:deepseek-v4-pro',
                    write: 'p1:deepseek-v4-pro',
                    rewrite: 'p1:deepseek-v4-pro',
                  }}
                >
                  <Form.Item name="plan" label="默认规划模型">
                    <ModelSelect style={{ width: '100%' }} />
                  </Form.Item>
                  <Form.Item name="write" label="默认正文模型">
                    <ModelSelect style={{ width: '100%' }} />
                  </Form.Item>
                  <Form.Item name="rewrite" label="默认重写模型">
                    <ModelSelect style={{ width: '100%' }} />
                  </Form.Item>
                  <Button type="primary" onClick={() => message.success('已保存')}>
                    保存
                  </Button>
                </Form>
              ),
            },
            {
              key: 'logs',
              label: '调用日志',
              children: (
                <Table
                  rowKey="key"
                  dataSource={mockCallLogs}
                  pagination={false}
                  columns={[
                    { title: '时间', dataIndex: 'time', width: 150 },
                    { title: '项目', dataIndex: 'project' },
                    { title: '类型', dataIndex: 'type', width: 80 },
                    { title: 'Provider', dataIndex: 'provider', width: 100 },
                    { title: 'Model', dataIndex: 'model' },
                    {
                      title: 'Tokens',
                      dataIndex: 'tokens',
                      width: 100,
                      render: (n: number) => n.toLocaleString(),
                    },
                    {
                      title: '状态',
                      dataIndex: 'status',
                      width: 80,
                      render: (s: string) => (
                        <Tag color={s === '成功' ? 'success' : 'error'}>{s}</Tag>
                      ),
                    },
                  ]}
                />
              ),
            },
          ]}
        />
      </div>

      <Drawer
        title="新建提供商"
        open={open}
        onClose={() => setOpen(false)}
        width={420}
        extra={
          <Button
            type="primary"
            onClick={async () => {
              await form.validateFields();
              message.success('已创建');
              setOpen(false);
              form.resetFields();
            }}
          >
            保存
          </Button>
        }
      >
        <Form form={form} layout="vertical" initialValues={{ protocol: 'OpenAI 兼容', enabled: true }}>
          <Form.Item name="name" label="名称" rules={[{ required: true }]}>
            <Input placeholder="DeepSeek" />
          </Form.Item>
          <Form.Item name="protocol" label="协议">
            <Input />
          </Form.Item>
          <Form.Item name="baseUrl" label="Base URL" rules={[{ required: true }]}>
            <Input placeholder="https://api.example.com/v1" />
          </Form.Item>
          <Form.Item name="apiKey" label="API Key" rules={[{ required: true }]}>
            <Input.Password />
          </Form.Item>
          <Form.Item name="enabled" label="启用" valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
      </Drawer>
    </div>
  );
}
