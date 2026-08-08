import { Button, Space, Table, Tag } from 'antd';
import dayjs from 'dayjs';
import type { KnowledgeItemPublic } from '../../api/client';
import { KnowledgeStatusTag } from '../../components/StatusTag';
import { categoryLabel } from './knowledgeLabels';

function formatSize(size: number | null | undefined): string {
  if (size == null) return '—';
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(0)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

type Props = {
  list: KnowledgeItemPublic[];
  loading: boolean;
  retryingId: string | null;
  onPreview: (row: KnowledgeItemPublic) => void;
  onRetry: (row: KnowledgeItemPublic) => void;
  onDelete: (row: KnowledgeItemPublic) => void;
};

export function KnowledgeTable({
  list,
  loading,
  retryingId,
  onPreview,
  onRetry,
  onDelete,
}: Props) {
  const columns = [
    {
      title: '名称',
      dataIndex: 'title',
      ellipsis: true,
      render: (title: string, row: KnowledgeItemPublic) => (
        <Space size={6}>
          <span>{title}</span>
          {row.scope === 'system' ? <Tag>内置</Tag> : null}
        </Space>
      ),
    },
    {
      title: '分类',
      dataIndex: 'category',
      width: 96,
      render: (cat: string | null | undefined) => categoryLabel(cat),
    },
    {
      title: '关键词',
      dataIndex: 'keywords',
      ellipsis: true,
      width: 120,
      render: (kw: string | null | undefined) => kw || '—',
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 96,
      render: (s: KnowledgeItemPublic['status']) => <KnowledgeStatusTag status={s} />,
    },
    {
      title: '大小',
      dataIndex: 'size',
      width: 88,
      render: (size: number | null) => formatSize(size),
    },
    {
      title: '上传时间',
      dataIndex: 'created_at',
      width: 150,
      render: (t: string) => dayjs(t).format('YYYY-MM-DD HH:mm'),
    },
    {
      title: '操作',
      width: 168,
      render: (_: unknown, row: KnowledgeItemPublic) => (
        <Space size={8} wrap>
          <Button
            type="link"
            style={{ padding: 0 }}
            disabled={row.status === 'processing'}
            onClick={() => onPreview(row)}
          >
            预览
          </Button>
          {row.scope === 'user' && (row.status === 'failed' || row.status === 'ready') ? (
            <Button
              type="link"
              style={{ padding: 0 }}
              loading={retryingId === row.id}
              onClick={() => onRetry(row)}
            >
              重试
            </Button>
          ) : null}
          {row.scope === 'system' ? (
            <span style={{ color: 'var(--color-text-quaternary)' }}>—</span>
          ) : (
            <Button type="link" danger style={{ padding: 0 }} onClick={() => onDelete(row)}>
              删除
            </Button>
          )}
        </Space>
      ),
    },
  ];

  return (
    <Table
      rowKey="id"
      columns={columns}
      dataSource={list}
      loading={loading}
      pagination={{ pageSize: 10 }}
      size="middle"
    />
  );
}
