import { Button, Form, Input, Modal, Select, Space, Switch, Table, Tag, message } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  createAdminUser,
  listAdminUsers,
  resetAdminUserPassword,
  revokeAdminUserSessions,
  updateAdminUser,
  type AdminUserItem,
} from '../../api/client';

const ROLE_OPTIONS = [
  { value: 'worker', label: '工作端' },
  { value: 'viewer', label: '观察员' },
  { value: 'admin', label: '管理员' },
];

/** 用户管理（供「团队协作」页签嵌入） */
export function AdminUsersPanel() {
  const [loading, setLoading] = useState(true);
  const [rows, setRows] = useState<AdminUserItem[]>([]);
  const [createOpen, setCreateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [resetTarget, setResetTarget] = useState<AdminUserItem | null>(null);
  const [resetting, setResetting] = useState(false);
  const [form] = Form.useForm<{
    username: string;
    password: string;
    role: string;
    nickname?: string;
  }>();
  const [resetForm] = Form.useForm<{ password: string }>();

  // 首次挂载时 loading 初值即 true，effect 内无需再同步置位
  const fetchRows = useCallback(async () => {
    try {
      const items = await listAdminUsers();
      setRows(items);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    await fetchRows();
  }, [fetchRows]);

  useEffect(() => {
    // 经微任务调度，保证 setState 发生在异步回调而非 effect 同步段
    void Promise.resolve().then(fetchRows);
  }, [fetchRows]);

  const toggleActive = useCallback(
    async (row: AdminUserItem, active: boolean) => {
      try {
        await updateAdminUser(row.id, { is_active: active });
        message.success(active ? '已启用' : '已禁用');
        await load();
      } catch (err) {
        message.error(err instanceof ApiError ? err.message : '操作失败');
      }
    },
    [load],
  );

  const changeRole = useCallback(
    async (row: AdminUserItem, role: string) => {
      try {
        await updateAdminUser(row.id, { role });
        message.success('角色已更新');
        await load();
      } catch (err) {
        message.error(err instanceof ApiError ? err.message : '角色更新失败');
      }
    },
    [load],
  );

  return (
    <>
      <div style={{ marginBottom: 16, display: 'flex', justifyContent: 'flex-end' }}>
        <Button type="primary" onClick={() => setCreateOpen(true)}>
          新建用户
        </Button>
      </div>
      <Table
        rowKey="id"
        loading={loading}
        dataSource={rows}
        pagination={{ pageSize: 20, showSizeChanger: false }}
        columns={[
          { title: '账号', dataIndex: 'username' },
          {
            title: '昵称',
            dataIndex: 'nickname',
            render: (v: string | null) => v ?? '—',
          },
          {
            title: '角色',
            dataIndex: 'role',
            width: 140,
            render: (r: string, row) => (
              <Select
                size="small"
                value={r}
                options={ROLE_OPTIONS}
                style={{ width: 110 }}
                onChange={(role) => void changeRole(row, role)}
              />
            ),
          },
          {
            title: '状态',
            dataIndex: 'is_active',
            width: 100,
            render: (active: boolean) =>
              active ? <Tag color="success">启用</Tag> : <Tag>禁用</Tag>,
          },
          {
            title: '首登改密',
            dataIndex: 'must_change_password',
            width: 100,
            render: (v: boolean) => (v ? '是' : '—'),
          },
          {
            title: '操作',
            width: 280,
            render: (_v, row) => (
              <Space size="small" wrap>
                <Switch
                  checked={row.is_active}
                  checkedChildren="启用"
                  unCheckedChildren="禁用"
                  onChange={(checked) => void toggleActive(row, checked)}
                />
                <Button size="small" onClick={() => setResetTarget(row)}>
                  重置口令
                </Button>
                <Button
                  size="small"
                  onClick={() => {
                    void (async () => {
                      try {
                        await revokeAdminUserSessions(row.id);
                        message.success('已撤销该用户全部会话');
                        await load();
                      } catch (err) {
                        message.error(err instanceof ApiError ? err.message : '撤销失败');
                      }
                    })();
                  }}
                >
                  撤销会话
                </Button>
              </Space>
            ),
          },
        ]}
      />

      <Modal
        title="新建用户"
        open={createOpen}
        confirmLoading={creating}
        onCancel={() => {
          setCreateOpen(false);
          form.resetFields();
        }}
        onOk={async () => {
          const values = await form.validateFields().catch(() => null);
          if (!values) return;
          setCreating(true);
          try {
            await createAdminUser({
              username: values.username,
              password: values.password,
              role: values.role,
              nickname: values.nickname,
            });
            message.success('用户已创建，首次登录须修改密码');
            setCreateOpen(false);
            form.resetFields();
            await load();
          } catch (err) {
            message.error(err instanceof ApiError ? err.message : '创建失败');
          } finally {
            setCreating(false);
          }
        }}
      >
        <Form form={form} layout="vertical" initialValues={{ role: 'worker' }}>
          <Form.Item
            name="username"
            label="账号"
            rules={[{ required: true, message: '请输入账号' }]}
          >
            <Input maxLength={32} />
          </Form.Item>
          <Form.Item
            name="password"
            label="初始密码"
            rules={[
              { required: true, message: '请输入密码' },
              { min: 6, message: '至少 6 位' },
            ]}
          >
            <Input.Password />
          </Form.Item>
          <Form.Item name="role" label="角色" rules={[{ required: true }]}>
            <Select options={ROLE_OPTIONS} />
          </Form.Item>
          <Form.Item name="nickname" label="昵称">
            <Input maxLength={64} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={resetTarget ? `重置口令 · ${resetTarget.username}` : '重置口令'}
        open={Boolean(resetTarget)}
        confirmLoading={resetting}
        onCancel={() => {
          setResetTarget(null);
          resetForm.resetFields();
        }}
        onOk={async () => {
          const values = await resetForm.validateFields().catch(() => null);
          if (!values) return;
          if (!resetTarget) return;
          setResetting(true);
          try {
            await resetAdminUserPassword(resetTarget.id, values.password);
            message.success('口令已重置，用户须重新登录并改密');
            setResetTarget(null);
            resetForm.resetFields();
            await load();
          } catch (err) {
            message.error(err instanceof ApiError ? err.message : '重置失败');
          } finally {
            setResetting(false);
          }
        }}
      >
        <Form form={resetForm} layout="vertical">
          <Form.Item
            name="password"
            label="新临时密码"
            rules={[
              { required: true, message: '请输入密码' },
              { min: 6, message: '至少 6 位' },
            ]}
          >
            <Input.Password />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
