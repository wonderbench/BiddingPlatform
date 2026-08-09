import { Button, Space, Table, Tag } from 'antd';
import dayjs from 'dayjs';
import type { KnowledgeItemPublic } from '../../api/client';
import { KnowledgeEnrichStatusTag, KnowledgeStatusTag } from '../../components/StatusTag';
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
      // 窄屏优先保住名称可读宽度，其余列压缩或横向滚动
      width: 280,
      render: (title: string, row: KnowledgeItemPublic) => (
        <Space size={6}>
          <span title={title}>{title}</span>
          {row.scope === 'system' ? <Tag>内置</Tag> : null}
        </Space>
      ),
    },
    {
      title: '分类',
      dataIndex: 'category',
      width: 88,
      ellipsis: true,
      render: (cat: string | null | undefined) => categoryLabel(cat),
    },
    {
      title: '关键词',
      dataIndex: 'keywords',
      ellipsis: true,
      width: 96,
      render: (kw: string | null | undefined) => kw || '—',
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 72,
      render: (s: KnowledgeItemPublic['status']) => <KnowledgeStatusTag status={s} />,
    },
    {
      title: '摘要',
      dataIndex: 'enrich_status',
      width: 100,
      render: (s: KnowledgeItemPublic['enrich_status'] | undefined, row: KnowledgeItemPublic) => {
        if (row.status === 'processing') return <Tag>等待解析</Tag>;
        if (row.status === 'failed') return '—';
        return <KnowledgeEnrichStatusTag status={s || 'pending'} />;
      },
    },
    {
      title: '大小',
      dataIndex: 'size',
      width: 72,
      render: (size: number | null) => formatSize(size),
    },
    {
      title: '上传时间',
      dataIndex: 'created_at',
      width: 110,
      render: (t: string) => (
        <span title={dayjs(t).format('YYYY-MM-DD HH:mm')}>
          {dayjs(t).format('MM-DD HH:mm')}
        </span>
      ),
    },
    {
      title: '操作',
      width: 60,
      render: (_: unknown, row: KnowledgeItemPublic) => (
        <Space size={4}>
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
          {row.scope === 'user' ? (
            <Button type="link" danger style={{ padding: 0 }} onClick={() => onDelete(row)}>
              删除
            </Button>
          ) : null}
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
      scroll={{ x: 860 }}
      tableLayout="fixed"
    />
  );
}
