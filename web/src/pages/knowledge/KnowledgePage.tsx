import { App, Button, Drawer, Space, Table, Tag, Upload } from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  ApiError,
  deleteKnowledge,
  getKnowledgeContent,
  listKnowledge,
  reparseKnowledge,
  uploadKnowledge,
  type KnowledgeItemPublic,
} from '../../api/client';
import { EmptyGuide } from '../../components/EmptyGuide';
import { PlanMarkdownPreview } from '../../components/PlanMarkdownPreview';
import { KnowledgeStatusTag } from '../../components/StatusTag';

function formatSize(size: number | null): string {
  if (size == null) return '—';
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(0)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

export function KnowledgePage() {
  const { message } = App.useApp();
  const [searchParams, setSearchParams] = useSearchParams();
  const [list, setList] = useState<KnowledgeItemPublic[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewTitle, setPreviewTitle] = useState('');
  const [previewContent, setPreviewContent] = useState('');
  const [previewLoading, setPreviewLoading] = useState(false);
  const [retryingId, setRetryingId] = useState<string | null>(null);
  const pollRef = useRef<number | null>(null);
  const previewFromQueryRef = useRef<string | null>(null);

  const reload = useCallback(
    async (quiet = false) => {
      if (!quiet) setLoading(true);
      try {
        const items = await listKnowledge();
        setList(items);
      } catch (err) {
        if (!quiet) {
          const msg = err instanceof ApiError ? err.message : '加载失败';
          message.error(msg);
        }
      } finally {
        if (!quiet) setLoading(false);
      }
    },
    [message],
  );

  useEffect(() => {
    void reload();
  }, [reload]);

  // processing 条目短轮询，直到无进行中任务
  useEffect(() => {
    const hasProcessing = list.some((it) => it.status === 'processing');
    if (!hasProcessing) {
      if (pollRef.current != null) {
        window.clearInterval(pollRef.current);
        pollRef.current = null;
      }
      return;
    }
    if (pollRef.current != null) return;
    pollRef.current = window.setInterval(() => {
      void reload(true);
    }, 2500);
    return () => {
      if (pollRef.current != null) {
        window.clearInterval(pollRef.current);
        pollRef.current = null;
      }
    };
  }, [list, reload]);

  const openPreview = useCallback(
    async (row: KnowledgeItemPublic) => {
      setPreviewOpen(true);
      setPreviewTitle(row.title);
      setPreviewContent('');
      setPreviewLoading(true);
      try {
        const data = await getKnowledgeContent(row.id);
        setPreviewTitle(data.title);
        setPreviewContent(data.content);
      } catch (err) {
        message.error(err instanceof ApiError ? err.message : '预览失败');
        setPreviewOpen(false);
      } finally {
        setPreviewLoading(false);
      }
    },
    [message],
  );

  // 写标侧栏「跳转正文」：?preview=<id> 自动打开预览
  useEffect(() => {
    const previewId = searchParams.get('preview');
    if (!previewId || loading) return;
    if (previewFromQueryRef.current === previewId) return;
    const row = list.find((it) => it.id === previewId);
    if (!row) {
      if (list.length > 0) {
        message.warning('未找到对应知识条目');
        previewFromQueryRef.current = previewId;
        const next = new URLSearchParams(searchParams);
        next.delete('preview');
        setSearchParams(next, { replace: true });
      }
      return;
    }
    previewFromQueryRef.current = previewId;
    void openPreview(row);
  }, [searchParams, list, loading, message, setSearchParams, openPreview]);

  const closePreview = () => {
    setPreviewOpen(false);
    if (searchParams.has('preview')) {
      const next = new URLSearchParams(searchParams);
      next.delete('preview');
      setSearchParams(next, { replace: true });
    }
  };

  const onRetry = async (row: KnowledgeItemPublic) => {
    setRetryingId(row.id);
    try {
      await reparseKnowledge(row.id);
      message.success('已重新排队解析');
      await reload(true);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '重试失败');
    } finally {
      setRetryingId(null);
    }
  };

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
      width: 140,
      render: (kw: string | null | undefined) => kw || '—',
    },
    {
      title: '摘要',
      dataIndex: 'summary',
      ellipsis: true,
      width: 180,
      render: (s: string | null | undefined) => s || '—',
    },
    {
      title: '类型',
      dataIndex: 'file_ext',
      width: 72,
      render: (ext: string | null | undefined) => ext || '—',
    },
    {
      title: '大小',
      dataIndex: 'size',
      width: 88,
      render: (size: number | null) => formatSize(size),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 96,
      render: (s: KnowledgeItemPublic['status']) => <KnowledgeStatusTag status={s} />,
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
            onClick={() => void openPreview(row)}
          >
            预览
          </Button>
          {row.scope === 'user' && (row.status === 'failed' || row.status === 'ready') ? (
            <Button
              type="link"
              style={{ padding: 0 }}
              loading={retryingId === row.id}
              onClick={() => void onRetry(row)}
            >
              重试
            </Button>
          ) : null}
          {row.scope === 'system' ? (
            <span style={{ color: 'var(--color-text-quaternary)' }}>—</span>
          ) : (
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
          )}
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
          支持 md/txt/pdf/docx（不含 .doc，请另存为 docx），单文件 ≤100MB。就绪资料可在写标第①步或正文抽屉中多选引用；生成时优先注入摘录。
        </div>
        {list.length === 0 && !loading ? (
          <EmptyGuide
            description="暂无资料。可上传历史方案、产品说明、标准段落。"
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

      <Drawer
        title={previewTitle || '预览'}
        width={720}
        open={previewOpen}
        onClose={closePreview}
        destroyOnClose
      >
        {previewLoading ? (
          <span style={{ color: 'var(--color-text-tertiary)' }}>加载中…</span>
        ) : (
          <PlanMarkdownPreview content={previewContent} />
        )}
      </Drawer>
    </div>
  );
}
