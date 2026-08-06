import {
  Button,
  Drawer,
  Form,
  Input,
  Popconfirm,
  Select,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  message,
} from 'antd';
import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  createAiProvider,
  createProviderModel,
  deleteAiProvider,
  getAiDefaults,
  getMineruSettings,
  listAiProviders,
  putAiDefaults,
  putMineruSettings,
  testAiProvider,
  testMineruConnection,
  updateAiProvider,
  type ProviderPublic,
} from '../../api/client';
import { ModelSelect } from '../../components/ModelSelect';
import { mockCallLogs } from '../../data/mock';

const PROTOCOL_OPTIONS = [
  { label: 'OpenAI 兼容', value: 'openai' },
  { label: 'Anthropic', value: 'anthropic' },
];

function protocolLabel(protocol: string): string {
  return PROTOCOL_OPTIONS.find((o) => o.value === protocol)?.label ?? protocol;
}

export function AiSettingsPage() {
  const [providers, setProviders] = useState<ProviderPublic[]>([]);
  const [loading, setLoading] = useState(true);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [mineruHint, setMineruHint] = useState('');
  const [providerForm] = Form.useForm();
  const [mineruForm] = Form.useForm();
  const [defaultsForm] = Form.useForm();

  const reloadProviders = useCallback(async () => {
    const items = await listAiProviders();
    setProviders(items);
    return items;
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [items, defaults, mineru] = await Promise.all([
        listAiProviders(),
        getAiDefaults(),
        getMineruSettings(),
      ]);
      setProviders(items);
      setMineruHint(mineru.token_hint);
      mineruForm.setFieldsValue({ model_version: mineru.model_version });
      defaultsForm.setFieldsValue({
        plan_model: defaults.plan_model,
        write_model: defaults.write_model,
        rewrite_model: defaults.rewrite_model,
      });
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '加载设置失败';
      message.error(msg);
    } finally {
      setLoading(false);
    }
  }, [defaultsForm, mineruForm]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const openCreate = () => {
    setEditingId(null);
    providerForm.resetFields();
    providerForm.setFieldsValue({ protocol: 'openai', enabled: true });
    setDrawerOpen(true);
  };

  const openEdit = (row: ProviderPublic) => {
    setEditingId(row.id);
    providerForm.setFieldsValue({
      name: row.name,
      protocol: row.protocol,
      base_url: row.base_url,
      enabled: row.enabled,
      api_key_hint: row.api_key_hint,
    });
    setDrawerOpen(true);
  };

  const saveProvider = async () => {
    const values = await providerForm.validateFields();
    try {
      if (editingId) {
        const payload: Record<string, unknown> = {
          name: values.name,
          protocol: values.protocol,
          base_url: values.base_url,
          enabled: values.enabled,
        };
        if (values.api_key) {
          payload.api_key = values.api_key;
        }
        await updateAiProvider(editingId, payload);
        message.success('已更新');
      } else {
        await createAiProvider({
          name: values.name,
          protocol: values.protocol,
          base_url: values.base_url,
          api_key: values.api_key,
          enabled: values.enabled,
        });
        message.success('已创建');
      }
      setDrawerOpen(false);
      providerForm.resetFields();
      await reloadProviders();
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '保存失败';
      message.error(msg);
    }
  };

  const addModelToEditing = async () => {
    if (!editingId) return;
    const values = await providerForm.validateFields(['new_model_id', 'new_display_name']);
    if (!values.new_model_id || !values.new_display_name) {
      message.warning('填写型号 ID 与显示名');
      return;
    }
    try {
      await createProviderModel(editingId, {
        model_id: values.new_model_id,
        display_name: values.new_display_name,
      });
      message.success('型号已添加');
      providerForm.setFieldsValue({ new_model_id: '', new_display_name: '' });
      const items = await reloadProviders();
      const row = items.find((p) => p.id === editingId);
      if (row) openEdit(row);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '添加型号失败';
      message.error(msg);
    }
  };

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
                    <Button type="primary" onClick={openCreate}>
                      新建提供商
                    </Button>
                  </div>
                  <Table
                    rowKey="id"
                    loading={loading}
                    pagination={false}
                    dataSource={providers}
                    columns={[
                      { title: '名称', dataIndex: 'name' },
                      {
                        title: '协议',
                        dataIndex: 'protocol',
                        render: (v: string) => protocolLabel(v),
                      },
                      { title: 'Base URL', dataIndex: 'base_url', ellipsis: true },
                      {
                        title: 'Key',
                        dataIndex: 'api_key_hint',
                        width: 100,
                      },
                      {
                        title: '型号',
                        dataIndex: 'models',
                        render: (models: ProviderPublic['models']) =>
                          models.map((m) => (
                            <Tag key={m.id}>{m.display_name}</Tag>
                          )),
                      },
                      {
                        title: '启用',
                        dataIndex: 'enabled',
                        width: 90,
                        render: (v: boolean, row) => (
                          <Switch
                            checked={v}
                            onChange={async (checked) => {
                              try {
                                await updateAiProvider(row.id, { enabled: checked });
                                setProviders((prev) =>
                                  prev.map((p) =>
                                    p.id === row.id ? { ...p, enabled: checked } : p,
                                  ),
                                );
                              } catch (err) {
                                const msg =
                                  err instanceof ApiError ? err.message : '更新失败';
                                message.error(msg);
                              }
                            }}
                          />
                        ),
                      },
                      {
                        title: '操作',
                        width: 200,
                        render: (_: unknown, row: ProviderPublic) => (
                          <Space>
                            <Button
                              type="link"
                              style={{ padding: 0 }}
                              onClick={async () => {
                                try {
                                  const res = await testAiProvider(row.id);
                                  message.success(res.message);
                                } catch (err) {
                                  const msg =
                                    err instanceof ApiError ? err.message : '连接失败';
                                  message.error(msg);
                                }
                              }}
                            >
                              测试连接
                            </Button>
                            <Button
                              type="link"
                              style={{ padding: 0 }}
                              onClick={() => openEdit(row)}
                            >
                              编辑
                            </Button>
                            <Popconfirm
                              title="删除该提供商？"
                              onConfirm={async () => {
                                try {
                                  await deleteAiProvider(row.id);
                                  message.success('已删除');
                                  await reloadProviders();
                                } catch (err) {
                                  const msg =
                                    err instanceof ApiError ? err.message : '删除失败';
                                  message.error(msg);
                                }
                              }}
                            >
                              <Button type="link" style={{ padding: 0 }} danger>
                                删除
                              </Button>
                            </Popconfirm>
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
                <Form form={mineruForm} layout="vertical" style={{ maxWidth: 480 }}>
                  {mineruHint ? (
                    <div style={{ marginBottom: 12, color: 'var(--bp-text-secondary)' }}>
                      已配置 Token：{mineruHint}
                    </div>
                  ) : null}
                  <Form.Item name="token" label="API Token（留空则不修改）">
                    <Input.Password placeholder="••••••••" />
                  </Form.Item>
                  <Form.Item name="model_version" label="默认 model_version">
                    <Input placeholder="vlm / pipeline" />
                  </Form.Item>
                  <Space>
                    <Button
                      type="primary"
                      onClick={async () => {
                        const values = mineruForm.getFieldsValue();
                        try {
                          const payload: { token?: string; model_version?: string } = {};
                          if (values.token) payload.token = values.token;
                          if (values.model_version) payload.model_version = values.model_version;
                          const res = await putMineruSettings(payload);
                          setMineruHint(res.token_hint);
                          mineruForm.setFieldValue('token', undefined);
                          message.success('已保存');
                        } catch (err) {
                          const msg = err instanceof ApiError ? err.message : '保存失败';
                          message.error(msg);
                        }
                      }}
                    >
                      保存
                    </Button>
                    <Button
                      onClick={async () => {
                        const token = mineruForm.getFieldValue('token');
                        try {
                          const res = await testMineruConnection(
                            token ? { token } : undefined,
                          );
                          message.success(res.message);
                        } catch (err) {
                          const msg = err instanceof ApiError ? err.message : '检查失败';
                          message.error(msg);
                        }
                      }}
                    >
                      连通性检查
                    </Button>
                  </Space>
                </Form>
              ),
            },
            {
              key: 'defaults',
              label: '默认模型',
              children: (
                <Form form={defaultsForm} layout="vertical" style={{ maxWidth: 480 }}>
                  <Form.Item name="plan_model" label="默认规划模型">
                    <ModelSelect providers={providers} style={{ width: '100%' }} />
                  </Form.Item>
                  <Form.Item name="write_model" label="默认正文模型">
                    <ModelSelect providers={providers} style={{ width: '100%' }} />
                  </Form.Item>
                  <Form.Item name="rewrite_model" label="默认重写模型">
                    <ModelSelect providers={providers} style={{ width: '100%' }} />
                  </Form.Item>
                  <Button
                    type="primary"
                    onClick={async () => {
                      const values = defaultsForm.getFieldsValue();
                      try {
                        await putAiDefaults(values);
                        message.success('已保存');
                      } catch (err) {
                        const msg = err instanceof ApiError ? err.message : '保存失败';
                        message.error(msg);
                      }
                    }}
                  >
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
        title={editingId ? '编辑提供商' : '新建提供商'}
        open={drawerOpen}
        onClose={() => {
          setDrawerOpen(false);
          setEditingId(null);
          providerForm.resetFields();
        }}
        width={420}
        extra={
          <Button type="primary" onClick={() => saveProvider()}>
            保存
          </Button>
        }
      >
        <Form form={providerForm} layout="vertical">
          <Form.Item name="name" label="名称" rules={[{ required: true }]}>
            <Input placeholder="DeepSeek" />
          </Form.Item>
          <Form.Item name="protocol" label="协议" rules={[{ required: true }]}>
            <Select options={PROTOCOL_OPTIONS} />
          </Form.Item>
          <Form.Item name="base_url" label="Base URL" rules={[{ required: true }]}>
            <Input placeholder="https://api.example.com/v1" />
          </Form.Item>
          {editingId ? (
            <Form.Item name="api_key_hint" label="当前 Key">
              <Input disabled />
            </Form.Item>
          ) : null}
          <Form.Item
            name="api_key"
            label={editingId ? '新 API Key（可选）' : 'API Key'}
            rules={editingId ? [] : [{ required: true }]}
          >
            <Input.Password />
          </Form.Item>
          <Form.Item name="enabled" label="启用" valuePropName="checked">
            <Switch />
          </Form.Item>
          {editingId ? (
            <>
              <div style={{ marginTop: 16, marginBottom: 8, fontWeight: 500 }}>添加型号</div>
              <Form.Item name="new_model_id" label="model_id">
                <Input placeholder="deepseek-chat" />
              </Form.Item>
              <Form.Item name="new_display_name" label="显示名">
                <Input placeholder="DeepSeek Chat" />
              </Form.Item>
              <Button onClick={() => addModelToEditing()}>添加型号</Button>
            </>
          ) : null}
        </Form>
      </Drawer>
    </div>
  );
}
