import { Button, Form, Input, Modal, Select, Switch, Table, Tag, Typography, message } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  createAdminUser,
  listAdminUsers,
  updateAdminUser,
  type AdminUserItem,
} from '../../api/client';
import { userRoleLabel } from '../../contexts/AuthContext';

const ROLE_OPTIONS = [
  { value: 'worker', label: '工作端' },
  { value: 'viewer', label: '观察员' },
  { value: 'admin', label: '管理员' },
];

export function AdminUsersPage() {
  const [loading, setLoading] = useState(true);
  const [rows, setRows] = useState<AdminUserItem[]>([]);
  const [createOpen, setCreateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [form] = Form.useForm<{
    username: string;
    password: string;
    role: string;
    nickname?: string;
  }>();

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const items = await listAdminUsers();
      setRows(items);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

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

  return (
    <div className="page">
      <div className="page-toolbar" style={{ display: 'flex', justifyContent: 'space-between' }}>
        <Typography.Title level={4} style={{ margin: 0 }}>
          用户管理
        </Typography.Title>
        <Button type="primary" onClick={() => setCreateOpen(true)}>
          新建用户
        </Button>
      </div>
      <div className="card">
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
              render: (r: string) => userRoleLabel(r),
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
              width: 120,
              render: (_v, row) => (
                <Switch
                  checked={row.is_active}
                  checkedChildren="启用"
                  unCheckedChildren="禁用"
                  onChange={(checked) => void toggleActive(row, checked)}
                />
              ),
            },
          ]}
        />
      </div>

      <Modal
        title="新建用户"
        open={createOpen}
        confirmLoading={creating}
        onCancel={() => {
          setCreateOpen(false);
          form.resetFields();
        }}
        onOk={() => {
          void form.validateFields().then(async (values) => {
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
          });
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
    </div>
  );
}
