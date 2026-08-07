import { App, Button, Space, Table, Tag, Upload } from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  deleteKnowledge,
  listKnowledge,
  uploadKnowledge,
  type KnowledgeItemPublic,
} from '../../api/client';
import { EmptyGuide } from '../../components/EmptyGuide';
import { KnowledgeStatusTag } from '../../components/StatusTag';

function formatSize(size: number | null): string {
  if (size == null) return '—';
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(0)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

export function KnowledgePage() {
  const { message } = App.useApp();
  const [list, setList] = useState<KnowledgeItemPublic[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const items = await listKnowledge();
      setList(items);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '加载失败';
      message.error(msg);
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => {
    void reload();
  }, [reload]);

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
      title: '关键词',
      dataIndex: 'keywords',
      ellipsis: true,
      width: 180,
      render: (kw: string | null) => kw || '—',
    },
    {
      title: '类型',
      dataIndex: 'file_ext',
      width: 80,
      render: (ext: string | null) => ext || '—',
    },
    {
      title: '大小',
      dataIndex: 'size',
      width: 100,
      render: (size: number | null) => formatSize(size),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 100,
      render: (s: KnowledgeItemPublic['status']) => <KnowledgeStatusTag status={s} />,
    },
    {
      title: '上传时间',
      dataIndex: 'created_at',
      width: 160,
      render: (t: string) => dayjs(t).format('YYYY-MM-DD HH:mm'),
    },
    {
      title: '操作',
      width: 100,
      render: (_: unknown, row: KnowledgeItemPublic) =>
        row.scope === 'system' ? (
          <span style={{ color: 'var(--color-text-quaternary)' }}>—</span>
        ) : (
          <Space>
            <Button
              type="link"
              danger
              style={{ padding: 0 }}
              onClick={() => {
                void (async () => {
                  try {
                    await deleteKnowledge(row.id);
                    message.success('已删除');
                    await reload();
                  } catch (err) {
                    message.error(err instanceof ApiError ? err.message : '删除失败');
                  }
                })();
              }}
            >
              删除
            </Button>
          </Space>
        ),
    },
  ];

  return (
    <div className="page">
      <div className="page-toolbar">
        <h1 className="page-title">知识库</h1>
        <Upload
          beforeUpload={(file) => {
            void (async () => {
              setUploading(true);
              try {
                await uploadKnowledge(file);
                message.success('上传成功');
                await reload();
              } catch (err) {
                message.error(err instanceof ApiError ? err.message : '上传失败');
              } finally {
                setUploading(false);
              }
            })();
            return false;
          }}
          showUploadList={false}
          accept=".md,.txt,.pdf,.markdown,.docx"
          disabled={uploading}
        >
          <Button type="primary" loading={uploading}>
            上传资料
          </Button>
        </Upload>
      </div>

      <div className="card">
        <div style={{ marginBottom: 12, color: 'var(--color-text-tertiary)', fontSize: 13 }}>
          支持 md/txt/pdf/docx，单文件 ≤100MB；PDF/Word 上传后自动解析正文
        </div>
        {list.length === 0 && !loading ? (
          <EmptyGuide
            description="暂无资料"
            primaryText="上传资料"
            onPrimary={() => message.info('请点击右上角上传')}
          />
        ) : (
          <Table
            rowKey="id"
            columns={columns}
            dataSource={list}
            loading={loading}
            pagination={{ pageSize: 10 }}
          />
        )}
      </div>
    </div>
  );
}
