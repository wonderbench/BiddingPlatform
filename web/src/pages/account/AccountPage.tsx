import { App, Avatar, Button, Form, Input, Switch, Upload } from 'antd';
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ApiError,
  clearStoredToken,
  fetchMe,
  updateMe,
  type UserPublic,
} from '../../api/client';
import { useUserAvatar } from '../../hooks/useUserAvatar';

export function AccountPage() {
  const navigate = useNavigate();
  const { message } = App.useApp();
  const { avatarUrl, updateAvatarFromFile, resetAvatar } = useUserAvatar();
  const [user, setUser] = useState<UserPublic | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm<{ nickname: string; phone: string }>();

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const me = await fetchMe();
        if (cancelled) return;
        setUser(me);
        form.setFieldsValue({
          nickname: me.nickname || '',
          phone: me.phone,
        });
      } catch (err) {
        if (!cancelled) {
          message.error(err instanceof ApiError ? err.message : '加载失败');
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [form, message]);

  return (
    <div className="page page-narrow">
      <div className="page-toolbar">
        <h1 className="page-title">个人中心</h1>
      </div>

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
                const updated = await updateMe({ nickname: values.nickname });
                setUser(updated);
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
                      .catch(() => message.error('头像上传失败'));
                    return false;
                  }}
                >
                  <Button type="primary">上传图片</Button>
                </Upload>
                <Button
                  onClick={() => {
                    resetAvatar();
                    message.success('已恢复默认头像');
                  }}
                >
                  恢复默认
                </Button>
              </div>
            </div>
          </Form.Item>
          <Form.Item name="nickname" label="昵称" rules={[{ required: true, message: '请输入昵称' }]}>
            <Input maxLength={20} disabled={loading} />
          </Form.Item>
          <Form.Item name="phone" label="手机号">
            <Input disabled />
          </Form.Item>
          {user ? (
            <div style={{ marginBottom: 16, color: 'var(--color-text-tertiary)', fontSize: 12 }}>
              账号 ID：{user.id}
            </div>
          ) : null}
          <Button type="primary" htmlType="submit" loading={saving} disabled={loading}>
            保存
          </Button>
        </Form>
      </div>

      <div className="card section-block">
        <div className="section-title" style={{ marginBottom: 16 }}>
          安全
        </div>
        <div style={{ color: 'var(--color-text-tertiary)', fontSize: 13, marginBottom: 12 }}>
          修改密码尚未开通，请通过重新注册或联系管理员处理。
        </div>
        <Form layout="vertical" style={{ maxWidth: 400 }} disabled>
          <Form.Item name="old" label="当前密码">
            <Input.Password />
          </Form.Item>
          <Form.Item name="next" label="新密码">
            <Input.Password />
          </Form.Item>
          <Button disabled>修改密码</Button>
        </Form>
      </div>

      <div className="card section-block">
        <div className="section-title" style={{ marginBottom: 16 }}>
          偏好
        </div>
        <Form layout="vertical" initialValues={{ ai_tip: true }}>
          <Form.Item name="ai_tip" label="显示 AI 提示条" valuePropName="checked">
            <Switch />
          </Form.Item>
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
