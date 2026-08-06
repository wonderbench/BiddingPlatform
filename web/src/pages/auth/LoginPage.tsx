import { Button, Checkbox, Form, Input, Tabs, Typography, message } from 'antd';
import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { ApiError, login as apiLogin, setStoredToken } from '../../api/client';
import logo from '../../assets/logo.png';

export function LoginPage() {
  const [tab, setTab] = useState('password');
  const [countdown, setCountdown] = useState(0);
  const [loading, setLoading] = useState(false);
  const [form] = Form.useForm();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const agreed = Form.useWatch('agree', form);

  useEffect(() => {
    if (countdown <= 0) return;
    const t = setTimeout(() => setCountdown((c) => c - 1), 1000);
    return () => clearTimeout(t);
  }, [countdown]);

  const sendCode = async () => {
    try {
      await form.validateFields(['phone']);
      setCountdown(60);
      message.info('MVP 请使用密码登录');
    } catch {
      /* ignore */
    }
  };

  const onFinish = async (values: { phone: string; password?: string; code?: string }) => {
    if (tab === 'code') {
      message.info('MVP 请切换到密码登录');
      setTab('password');
      return;
    }
    if (!values.password) {
      message.error('请输入密码');
      return;
    }
    setLoading(true);
    try {
      const data = await apiLogin({ phone: values.phone, password: values.password });
      setStoredToken(data.access_token);
      message.success('登录成功');
      navigate(params.get('redirect') || '/home');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '登录失败';
      message.error(msg);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-page">
      <div className="auth-inner">
        <div className="auth-brand">
          <img src={logo} alt="标书 AI" className="auth-logo" />
          <Typography.Title level={2} className="auth-product">
            标书 AI
          </Typography.Title>
          <Typography.Paragraph className="auth-tagline">
            解析招标文件，规划并生成单本技术标
          </Typography.Paragraph>
        </div>
        <div className="auth-card card">
          <Tabs
            activeKey={tab}
            onChange={setTab}
            items={[
              { key: 'password', label: '密码登录' },
              { key: 'code', label: '验证码登录' },
            ]}
          />
          <Form form={form} layout="vertical" onFinish={onFinish} initialValues={{ agree: false }}>
            <Form.Item
              name="phone"
              label="手机号"
              rules={[
                { required: true, message: '请输入手机号' },
                { pattern: /^1\d{10}$/, message: '请输入 11 位手机号' },
              ]}
            >
              <Input placeholder="13800138000" maxLength={11} />
            </Form.Item>
            {tab === 'code' ? (
              <Form.Item
                name="code"
                label="验证码"
                rules={[{ required: true, message: '请输入验证码' }]}
              >
                <Input
                  placeholder="123456"
                  maxLength={6}
                  suffix={
                    <Button type="link" disabled={countdown > 0} onClick={sendCode} style={{ padding: 0 }}>
                      {countdown > 0 ? `${countdown}s` : '获取验证码'}
                    </Button>
                  }
                />
              </Form.Item>
            ) : (
              <Form.Item
                name="password"
                label="密码"
                rules={[
                  { required: true, message: '请输入密码' },
                  { min: 8, message: '至少 8 位' },
                ]}
              >
                <Input.Password placeholder="至少 8 位" />
              </Form.Item>
            )}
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
            <Button type="primary" htmlType="submit" block loading={loading} disabled={!agreed}>
              登录
            </Button>
            <div className="auth-links">
              <Link to="/register">去注册</Link>
              <a href="#forgot">找回密码</a>
            </div>
          </Form>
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
