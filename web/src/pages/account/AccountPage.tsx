import { App, Avatar, Button, Form, Input, Switch, Table, Upload, Alert, Typography } from 'antd';
import dayjs from 'dayjs';
import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import {
  ApiError,
  changePassword,
  clearStoredToken,
  fetchWorkSummary,
  setStoredToken,
  updateMe,
  type WorkSummaryResponse,
} from '../../api/client';
import { useAuth, userRoleLabel } from '../../contexts/AuthContext';
import { useUserAvatar } from '../../hooks/useUserAvatar';

export function AccountPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const forcePassword = searchParams.get('forcePassword') === '1';
  const { message } = App.useApp();
  const { user, refreshMe } = useAuth();
  const { avatarUrl, updateAvatarFromFile } = useUserAvatar();
  const [saving, setSaving] = useState(false);
  const [pwdSaving, setPwdSaving] = useState(false);
  const [form] = Form.useForm<{ nickname: string }>();
  const [pwdForm] = Form.useForm<{
    old_password: string;
    new_password: string;
    confirm_password: string;
  }>();
  const [aiTip, setAiTip] = useState(() => {
    try {
      const raw = localStorage.getItem('bp.ai_tip');
      return raw == null ? true : raw === '1';
    } catch {
      return true;
    }
  });
  const [work, setWork] = useState<WorkSummaryResponse | null>(null);

  useEffect(() => {
    if (user) {
      form.setFieldsValue({ nickname: user.nickname || '' });
    }
  }, [user, form]);

  useEffect(() => {
    if (!user || user.must_change_password) return;
    let cancelled = false;
    void fetchWorkSummary()
      .then((data) => {
        if (!cancelled) setWork(data);
      })
      .catch(() => {
        if (!cancelled) setWork(null);
      });
    return () => {
      cancelled = true;
    };
  }, [user]);

  if (!user) {
    return null;
  }

  return (
    <div className="page page-narrow">
      <div className="page-toolbar">
        <h1 className="page-title">个人中心</h1>
      </div>

      {forcePassword || user.must_change_password ? (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 16 }}
          message="请先修改密码后再使用系统其他功能"
        />
      ) : null}

      <div className="card section-block">
        <div className="section-title" style={{ marginBottom: 16 }}>
          基本资料
        </div>
        <Form
          form={form}
          layout="vertical"
          style={{ maxWidth: 400 }}
          onFinish={(values) => {
            void (async () => {
              setSaving(true);
              try {
                await updateMe({ nickname: values.nickname });
                await refreshMe();
                message.success('已保存');
              } catch (err) {
                message.error(err instanceof ApiError ? err.message : '保存失败');
              } finally {
                setSaving(false);
              }
            })();
          }}
        >
          <Form.Item label="头像">
            <div className="account-avatar-row">
              <Avatar size={72} src={avatarUrl} />
              <div className="account-avatar-actions">
                <Upload
                  accept="image/png,image/jpeg,image/jpg,image/webp"
                  showUploadList={false}
                  beforeUpload={(file) => {
                    if (file.size > 5 * 1024 * 1024) {
                      message.error('图片需 ≤5MB');
                      return false;
                    }
                    void updateAvatarFromFile(file)
                      .then(() => message.success('头像已更新'))
                      .catch((err) =>
                        message.error(err instanceof ApiError ? err.message : '头像上传失败'),
                      );
                    return false;
                  }}
                >
                  <Button type="primary">上传图片</Button>
                </Upload>
              </div>
            </div>
          </Form.Item>
          <Form.Item label="账号">
            <Input value={user.username} disabled />
          </Form.Item>
          <Form.Item label="角色">
            <Input value={userRoleLabel(user.role)} disabled />
          </Form.Item>
          <Form.Item name="nickname" label="昵称" rules={[{ required: true, message: '请输入昵称' }]}>
            <Input maxLength={64} />
          </Form.Item>
          <div style={{ marginBottom: 16, color: 'var(--color-text-tertiary)', fontSize: 12 }}>
            账号 ID：{user.id}
            {work?.last_login_at
              ? ` · 最近登录 ${dayjs(work.last_login_at).format('YYYY-MM-DD HH:mm')}`
              : null}
          </div>
          <Button type="primary" htmlType="submit" loading={saving}>
            保存
          </Button>
        </Form>
      </div>

      <div className="card section-block">
        <div className="section-title" style={{ marginBottom: 16 }}>
          安全
        </div>
        <Form
          form={pwdForm}
          layout="vertical"
          style={{ maxWidth: 400 }}
          onFinish={(values) => {
            void (async () => {
              setPwdSaving(true);
              try {
                const token = await changePassword({
                  old_password: values.old_password,
                  new_password: values.new_password,
                });
                setStoredToken(token.access_token);
                pwdForm.resetFields();
                await refreshMe();
                message.success('密码已修改（其他设备会话已失效）');
                if (forcePassword || user.must_change_password) {
                  navigate('/home');
                }
              } catch (err) {
                message.error(err instanceof ApiError ? err.message : '修改失败');
              } finally {
                setPwdSaving(false);
              }
            })();
          }}
        >
          <Form.Item
            name="old_password"
            label="当前密码"
            rules={[{ required: true, message: '请输入当前密码' }]}
          >
            <Input.Password autoComplete="current-password" />
          </Form.Item>
          <Form.Item
            name="new_password"
            label="新密码"
            rules={[
              { required: true, message: '请输入新密码' },
              { min: 6, message: '至少 6 位' },
            ]}
          >
            <Input.Password autoComplete="new-password" />
          </Form.Item>
          <Form.Item
            name="confirm_password"
            label="再次确认"
            dependencies={['new_password']}
            rules={[
              { required: true, message: '请再次输入新密码' },
              ({ getFieldValue }) => ({
                validator(_, value) {
                  if (!value || getFieldValue('new_password') === value) {
                    return Promise.resolve();
                  }
                  return Promise.reject(new Error('两次输入的密码不一致'));
                },
              }),
            ]}
          >
            <Input.Password autoComplete="new-password" />
          </Form.Item>
          <Button type="primary" htmlType="submit" loading={pwdSaving}>
            修改密码
          </Button>
        </Form>
      </div>

      {!user.must_change_password ? (
        <div className="card section-block">
          <div className="section-title" style={{ marginBottom: 12 }}>
            我的工作
          </div>
          <Typography.Paragraph type="secondary" style={{ marginBottom: 12 }}>
            <Link to="/settings/ai">默认模型设置</Link>
            {' · '}
            <Link to="/assets/knowledge">知识库</Link>
            {' · '}
            <Link to="/assets/images">图片库</Link>
          </Typography.Paragraph>
          <Table
            size="small"
            pagination={false}
            rowKey="id"
            style={{ marginBottom: 16 }}
            dataSource={work?.recent_projects ?? []}
            locale={{ emptyText: '暂无最近项目' }}
            columns={[
              {
                title: '最近项目',
                dataIndex: 'title',
                render: (title: string, row: { id: string }) => (
                  <Link to={`/bids/${row.id}/extract`}>{title}</Link>
                ),
              },
              { title: '步骤', dataIndex: 'current_step', width: 100 },
              {
                title: '更新',
                dataIndex: 'updated_at',
                width: 140,
                render: (t: string) => dayjs(t).format('MM-DD HH:mm'),
              },
            ]}
          />
          <Table
            size="small"
            pagination={false}
            rowKey="id"
            dataSource={[...(work?.active_jobs ?? []), ...(work?.failed_jobs ?? [])]}
            locale={{ emptyText: '暂无运行中/失败任务' }}
            columns={[
              { title: '任务', dataIndex: 'type' },
              { title: '状态', dataIndex: 'status', width: 100 },
              {
                title: '错误',
                dataIndex: 'error',
                ellipsis: true,
                render: (v: string | null) => v ?? '—',
              },
            ]}
          />
        </div>
      ) : null}

      <div className="card section-block">
        <div className="section-title" style={{ marginBottom: 16 }}>
          偏好
        </div>
        <Form layout="vertical">
          <Form.Item label="显示 AI 提示条">
            <Switch
              checked={aiTip}
              onChange={(checked) => {
                setAiTip(checked);
                try {
                  localStorage.setItem('bp.ai_tip', checked ? '1' : '0');
                } catch {
                  /* ignore quota */
                }
                window.dispatchEvent(new Event('bp-ai-tip-change'));
                message.success(checked ? '已开启 AI 提示条' : '已关闭 AI 提示条');
              }}
            />
          </Form.Item>
          <div style={{ marginBottom: 12, color: 'var(--color-text-tertiary)', fontSize: 12 }}>
            角色说明：{userRoleLabel(user.role)}
            {user.role === 'viewer' ? '（只读观察，不可写标）' : null}
            {user.role === 'worker' ? '（可写标与导出，不可改系统密钥）' : null}
            {user.role === 'admin' ? '（含系统配置与账号管理）' : null}
          </div>
          <Button
            danger
            onClick={() => {
              clearStoredToken();
              navigate('/login');
            }}
          >
            退出登录
          </Button>
        </Form>
      </div>
    </div>
  );
}
