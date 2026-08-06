import { Avatar, Button, Form, Input, Switch, Upload, message } from 'antd';
import { useNavigate } from 'react-router-dom';
import { clearStoredToken } from '../../api/client';
import { currentUser } from '../../data/mock';
import { useUserAvatar } from '../../hooks/useUserAvatar';

export function AccountPage() {
  const navigate = useNavigate();
  const { avatarUrl, updateAvatarFromFile, resetAvatar } = useUserAvatar();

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
          layout="vertical"
          style={{ maxWidth: 400 }}
          initialValues={{ nickname: currentUser.nickname, phone: currentUser.phone }}
          onFinish={() => message.success('已保存')}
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
                <Button onClick={() => {
                  resetAvatar();
                  message.success('已恢复默认头像');
                }}>
                  恢复默认
                </Button>
              </div>
            </div>
          </Form.Item>
          <Form.Item name="nickname" label="昵称" rules={[{ required: true }]}>
            <Input maxLength={20} />
          </Form.Item>
          <Form.Item name="phone" label="手机号">
            <Input disabled />
          </Form.Item>
          <Button type="primary" htmlType="submit">
            保存
          </Button>
        </Form>
      </div>

      <div className="card section-block">
        <div className="section-title" style={{ marginBottom: 16 }}>
          安全
        </div>
        <Form
          layout="vertical"
          style={{ maxWidth: 400 }}
          onFinish={() => message.success('密码已更新')}
        >
          <Form.Item
            name="old"
            label="当前密码"
            rules={[{ required: true, message: '请输入当前密码' }]}
          >
            <Input.Password />
          </Form.Item>
          <Form.Item
            name="next"
            label="新密码"
            rules={[
              { required: true },
              { min: 8, message: '至少 8 位' },
            ]}
          >
            <Input.Password />
          </Form.Item>
          <Button htmlType="submit">修改密码</Button>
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
