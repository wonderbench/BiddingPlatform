import { Button, Checkbox, Form, Input, Typography, message } from 'antd';
import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  ApiError,
  login as apiLogin,
  register as apiRegister,
  setStoredToken,
} from '../../api/client';
import logo from '../../assets/logo.png';

export function RegisterPage() {
  const [countdown, setCountdown] = useState(0);
  const [loading, setLoading] = useState(false);
  const [form] = Form.useForm();
  const navigate = useNavigate();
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
      message.info('MVP 注册无需验证码，可直接提交');
    } catch {
      /* ignore */
    }
  };

  const onFinish = async (values: {
    phone: string;
    password: string;
    nickname?: string;
  }) => {
    setLoading(true);
    try {
      await apiRegister({
        phone: values.phone,
        password: values.password,
        nickname: values.nickname?.trim() || undefined,
      });
      const token = await apiLogin({ phone: values.phone, password: values.password });
      setStoredToken(token.access_token);
      message.success('注册成功');
      navigate('/home');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '注册失败';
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
          <Typography.Title level={4} style={{ marginTop: 0 }}>
            注册
          </Typography.Title>
          <Form form={form} layout="vertical" onFinish={onFinish} initialValues={{ agree: false }}>
            <Form.Item
              name="phone"
              label="手机号"
              rules={[
                { required: true },
                { pattern: /^1\d{10}$/, message: '请输入 11 位手机号' },
              ]}
            >
              <Input placeholder="13800138000" maxLength={11} />
            </Form.Item>
            <Form.Item name="code" label="验证码" rules={[{ required: true }]}>
              <Input
                placeholder="任意 6 位（MVP 不校验）"
                maxLength={6}
                suffix={
                  <Button type="link" disabled={countdown > 0} onClick={sendCode} style={{ padding: 0 }}>
                    {countdown > 0 ? `${countdown}s` : '获取验证码'}
                  </Button>
                }
              />
            </Form.Item>
            <Form.Item
              name="password"
              label="密码"
              rules={[
                { required: true },
                { min: 8, message: '至少 8 位' },
                {
                  pattern: /^(?=.*[A-Za-z])(?=.*\d).+$/,
                  message: '需含字母和数字',
                },
              ]}
            >
              <Input.Password placeholder="至少 8 位，含字母数字" />
            </Form.Item>
            <Form.Item
              name="confirm"
              label="确认密码"
              dependencies={['password']}
              rules={[
                { required: true },
                ({ getFieldValue }) => ({
                  validator(_, value) {
                    if (!value || getFieldValue('password') === value) return Promise.resolve();
                    return Promise.reject(new Error('两次密码不一致'));
                  },
                }),
              ]}
            >
              <Input.Password placeholder="再次输入密码" />
            </Form.Item>
            <Form.Item name="nickname" label="昵称">
              <Input placeholder="可选" maxLength={20} />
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
            <Button type="primary" htmlType="submit" block loading={loading} disabled={!agreed}>
              注册
            </Button>
            <div className="auth-links">
              <Link to="/login">已有账号，去登录</Link>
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
