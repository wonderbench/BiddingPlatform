import { Button, Select, Space, Table, Tag, Typography, message } from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  cancelAdminJob,
  listAdminJobs,
  retryAdminJob,
  type AdminJobItem,
} from '../../api/client';
import { useAuth } from '../../contexts/useAuth';

const STATUS_OPTIONS = [
  { value: '', label: '全部状态' },
  { value: 'pending', label: 'pending' },
  { value: 'running', label: 'running' },
  { value: 'succeeded', label: 'succeeded' },
  { value: 'failed', label: 'failed' },
  { value: 'cancelled', label: 'cancelled' },
];

/** Job 运维列表（团队协作页签） */
export function AdminJobsPanel() {
  const { user } = useAuth();
  const isAdmin = user?.role === 'admin';
  const [loading, setLoading] = useState(true);
  const [rows, setRows] = useState<AdminJobItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState('');
  const [heartbeat, setHeartbeat] = useState<string>('—');

  // 翻页/筛选变化时在渲染期切回加载态，避免在 effect 里同步 setState
  const queryKey = `${page}|${status}`;
  const [prevQueryKey, setPrevQueryKey] = useState(queryKey);
  if (queryKey !== prevQueryKey) {
    setPrevQueryKey(queryKey);
    setLoading(true);
  }

  const load = useCallback(async () => {
    try {
      const data = await listAdminJobs({
        status: status || undefined,
        page,
        page_size: 20,
      });
      setRows(data.items);
      setTotal(data.total);
      const hb = data.worker_heartbeat;
      setHeartbeat(hb?.at ? `${hb.worker_id ?? 'worker'} · ${dayjs(hb.at).format('MM-DD HH:mm:ss')}` : '暂无心跳');
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, [page, status]);

  const reload = useCallback(() => {
    setLoading(true);
    return load();
  }, [load]);

  useEffect(() => {
    // 经微任务调度，保证 setState 发生在异步回调而非 effect 同步段
    void Promise.resolve().then(load);
  }, [load]);

  return (
    <>
      <div style={{ marginBottom: 12, display: 'flex', justifyContent: 'space-between', gap: 12 }}>
        <Space>
          <Select
            style={{ width: 160 }}
            value={status}
            options={STATUS_OPTIONS}
            onChange={(v) => {
              setPage(1);
              setStatus(v);
            }}
          />
          <Button onClick={() => void reload()}>刷新</Button>
        </Space>
        <Typography.Text type="secondary">Worker 心跳：{heartbeat}</Typography.Text>
      </div>
      <Table
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={rows}
        pagination={{
          current: page,
          pageSize: 20,
          total,
          showSizeChanger: false,
          onChange: (p) => setPage(p),
        }}
        columns={[
          { title: '类型', dataIndex: 'type', width: 140 },
          {
            title: '状态',
            dataIndex: 'status',
            width: 110,
            render: (s: string) => <Tag>{s}</Tag>,
          },
          {
            title: '排队(s)',
            dataIndex: 'queue_age_sec',
            width: 80,
            render: (v: number | null) => (v == null ? '—' : v),
          },
          { title: 'attempts', dataIndex: 'attempts', width: 80 },
          {
            title: '错误',
            dataIndex: 'error',
            ellipsis: true,
            render: (v: string | null) => v ?? '—',
          },
          {
            title: '更新',
            dataIndex: 'updated_at',
            width: 140,
            render: (t: string) => dayjs(t).format('MM-DD HH:mm'),
          },
          {
            title: '操作',
            width: 160,
            render: (_v, row) =>
              isAdmin ? (
                <Space size="small">
                  {(row.status === 'pending' || row.status === 'running') && (
                    <Button
                      size="small"
                      danger
                      onClick={() => {
                        void (async () => {
                          try {
                            await cancelAdminJob(row.id);
                            message.success('已请求取消');
                            await reload();
                          } catch (err) {
                            message.error(err instanceof ApiError ? err.message : '取消失败');
                          }
                        })();
                      }}
                    >
                      取消
                    </Button>
                  )}
                  {(row.status === 'failed' || row.status === 'cancelled') && (
                    <Button
                      size="small"
                      onClick={() => {
                        void (async () => {
                          try {
                            await retryAdminJob(row.id);
                            message.success('已重新入队');
                            await reload();
                          } catch (err) {
                            message.error(err instanceof ApiError ? err.message : '重试失败');
                          }
                        })();
                      }}
                    >
                      重试
                    </Button>
                  )}
                </Space>
              ) : (
                '—'
              ),
          },
        ]}
      />
    </>
  );
}
