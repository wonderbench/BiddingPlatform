import { CopyOutlined, DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { Alert, App, Button, Card, Form, Input, Popconfirm, Select, Space, Table, Tag } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ApiError,
  createIntegrationToken,
  listIntegrationTokens,
  revokeIntegrationToken,
  type IntegrationTokenPublic,
} from '../../api/client';
import { WorkspaceHeader } from '../../components/WorkspaceHeader';
import styles from './IntegrationTokensPage.module.css';

const SCOPE_OPTIONS = [
  'project:read',
  'job:read',
  'parse:read',
  'parse:write',
  'plan:read',
  'plan:write',
  'outline:read',
  'outline:write',
  'chapter:read',
  'chapter:write',
].map((value) => ({ label: value, value }));

export function IntegrationTokensPage() {
  const { message } = App.useApp();
  const navigate = useNavigate();
  const { id: projectId } = useParams();
  const [form] = Form.useForm<{ name: string; scopes: string[]; expires_in_days: number }>();
  const [items, setItems] = useState<IntegrationTokenPublic[]>([]);
  const [loading, setLoading] = useState(true);
  const [issuing, setIssuing] = useState(false);
  const [issuedToken, setIssuedToken] = useState<string | null>(null);
  // 切换项目时在渲染期恢复加载态，避免 effect 内同步 setState
  const [prevProjectId, setPrevProjectId] = useState(projectId);
  if (projectId !== prevProjectId) {
    setPrevProjectId(projectId);
    setLoading(true);
  }

  const reload = useCallback(() => {
    if (!projectId) return Promise.resolve();
    return listIntegrationTokens(projectId)
      .then(setItems)
      .catch((error) => {
        message.error(error instanceof ApiError ? error.message : '加载集成令牌失败');
      })
      .finally(() => setLoading(false));
  }, [message, projectId]);

  useEffect(() => {
    void reload();
  }, [reload]);

  if (!projectId) return null;

  const issue = async () => {
    const values = await form.validateFields().catch(() => null);
    if (!values) return;
    setIssuing(true);
    try {
      const created = await createIntegrationToken(projectId, values);
      setIssuedToken(created.token);
      form.resetFields();
      setLoading(true);
      await reload();
    } catch (error) {
      message.error(error instanceof ApiError ? error.message : '签发集成令牌失败');
    } finally {
      setIssuing(false);
    }
  };

  const copyIssuedToken = async () => {
    if (!issuedToken) return;
    try {
      await navigator.clipboard.writeText(issuedToken);
      message.success('令牌已复制');
    } catch {
      message.error('复制失败，请手动复制');
    }
  };

  const revoke = async (tokenId: string) => {
    try {
      await revokeIntegrationToken(projectId, tokenId);
      message.success('已撤销');
      setLoading(true);
      await reload();
    } catch (error) {
      message.error(error instanceof ApiError ? error.message : '撤销失败');
    }
  };

  return (
    <div className={styles.page}>
      <WorkspaceHeader bidId={projectId} />
      <div className={styles.content}>
        <Space className={styles.titleRow} align="center">
          <Button onClick={() => navigate(`/bids/${projectId}/extract`)}>返回写标</Button>
          <h1>外部集成</h1>
        </Space>
        <Alert
          className={styles.notice}
          type="warning"
          showIcon
          message="令牌仅限当前项目，并按 scope 限制草稿读写。保存后无法再次查看明文。"
        />
        {issuedToken ? (
          <Alert
            className={styles.notice}
            type="success"
            showIcon
            message="请立即复制并妥善保存该令牌"
            description={
              <Space.Compact className={styles.tokenValue}>
                <Input value={issuedToken} readOnly aria-label="新签发的集成令牌" />
                <Button icon={<CopyOutlined />} onClick={() => void copyIssuedToken()}>
                  复制
                </Button>
              </Space.Compact>
            }
            closable
            onClose={() => setIssuedToken(null)}
          />
        ) : null}
        <Card title="签发令牌" className={styles.card}>
          <Form form={form} layout="vertical" initialValues={{ expires_in_days: 30 }}>
            <Form.Item label="名称" name="name" rules={[{ required: true, message: '请输入用途名称' }]}>
              <Input maxLength={80} placeholder="例如：本地 Codex 协作" />
            </Form.Item>
            <Form.Item label="权限" name="scopes" rules={[{ required: true, message: '至少选择一个 scope' }]}>
              <Select mode="multiple" options={SCOPE_OPTIONS} placeholder="选择可访问的资源与操作" />
            </Form.Item>
            <Form.Item label="有效期" name="expires_in_days" rules={[{ required: true }]}>
              <Select options={[7, 30, 60, 90].map((value) => ({ label: `${value} 天`, value }))} />
            </Form.Item>
            <Button type="primary" icon={<PlusOutlined />} loading={issuing} onClick={() => void issue()}>
              签发令牌
            </Button>
          </Form>
        </Card>
        <Card title="已签发令牌" className={styles.card}>
          <Table
            rowKey="id"
            loading={loading}
            pagination={false}
            dataSource={items}
            columns={[
              { title: '名称', dataIndex: 'name', width: 180 },
              {
                title: '权限',
                dataIndex: 'scopes',
                render: (scopes: string[]) => scopes.map((scope) => <Tag key={scope}>{scope}</Tag>),
              },
              { title: '到期时间', dataIndex: 'expires_at', width: 190, render: (value: string) => new Date(value).toLocaleString() },
              { title: '最近使用', dataIndex: 'last_used_at', width: 170, render: (value?: string | null) => (value ? new Date(value).toLocaleString() : '未使用') },
              {
                title: '操作',
                width: 90,
                render: (_, row: IntegrationTokenPublic) =>
                  row.revoked_at ? <Tag color="default">已撤销</Tag> : (
                    <Popconfirm title="撤销后无法恢复，是否继续？" onConfirm={() => revoke(row.id)}>
                      <Button type="link" danger icon={<DeleteOutlined />}>撤销</Button>
                    </Popconfirm>
                  ),
              },
            ]}
          />
        </Card>
      </div>
    </div>
  );
}
