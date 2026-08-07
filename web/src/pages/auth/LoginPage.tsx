import { Button, Checkbox, Form, Input, Typography, message } from 'antd';
import { useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  ApiError,
  fetchMe,
  login as apiLogin,
  setStoredToken,
} from '../../api/client';
import logo from '../../assets/logo.png';
import loginHero from '../../assets/logoinpic.png';

const PRODUCT_NAME = '路润集团智慧投标管理平台';

export function LoginPage() {
  const [loading, setLoading] = useState(false);
  const [form] = Form.useForm();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const agreed = Form.useWatch('agree', form);

  const onFinish = async (values: { username: string; password: string }) => {
    setLoading(true);
    try {
      const data = await apiLogin({ username: values.username, password: values.password });
      setStoredToken(data.access_token);
      const me = await fetchMe();
      message.success('登录成功');
      if (me.must_change_password) {
        navigate('/account?forcePassword=1');
        return;
      }
      if (me.role === 'viewer') {
        navigate('/observe');
        return;
      }
      const redirect = params.get('redirect');
      if (redirect && redirect !== '/observe') {
        navigate(redirect);
      } else {
        navigate('/home');
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '登录失败';
      message.error(msg);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-page">
      <div className="auth-shell">
        <header className="auth-brand-bar">
          <img src={logo} alt={PRODUCT_NAME} className="auth-logo" />
          <Typography.Title level={1} className="auth-product">
            {PRODUCT_NAME}
          </Typography.Title>
        </header>

        <div className="auth-inner">
          <div className="auth-visual">
            <img src={loginHero} alt="" className="auth-hero-img" />
            <ul className="auth-feature-tags">
              <li className="auth-feature-tag">AI赋能应用</li>
              <li className="auth-feature-tag">智能标书生成</li>
              <li className="auth-feature-tag">高效素材管理</li>
            </ul>
          </div>

          <div className="auth-card card">
            <Typography.Title level={4} className="auth-card-title">
              密码登录
            </Typography.Title>
            <Form form={form} layout="vertical" onFinish={onFinish} initialValues={{ agree: false }}>
              <Form.Item
                name="username"
                label="账号"
                rules={[{ required: true, message: '请输入账号' }]}
              >
                <Input placeholder="admin1" maxLength={32} autoComplete="username" size="large" />
              </Form.Item>
              <Form.Item
                name="password"
                label="密码"
                rules={[
                  { required: true, message: '请输入密码' },
                  { min: 6, message: '至少 6 位' },
                ]}
              >
                <Input.Password
                  placeholder="至少 6 位"
                  autoComplete="current-password"
                  size="large"
                />
              </Form.Item>
              <Form.Item
                name="agree"
                valuePropName="checked"
                rules={[
                  {
                    validator: (_, v) =>
                      v ? Promise.resolve() : Promise.reject(new Error('请先同意协议')),
                  },
                ]}
              >
                <Checkbox>
                  同意 <a href="#terms">用户协议</a> 与 <a href="#privacy">隐私政策</a>
                </Checkbox>
              </Form.Item>
              <Button
                type="primary"
                htmlType="submit"
                block
                size="large"
                loading={loading}
                disabled={!agreed}
              >
                登录
              </Button>
            </Form>
          </div>
        </div>
      </div>

      <footer className="auth-footer">
        <a href="#terms">用户协议</a>
        <span>·</span>
        <a href="#privacy">隐私政策</a>
        <span>·</span>
        <span>备案号占位</span>
      </footer>
    </div>
  );
}
