import { Input, Table, Typography, message } from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  fetchAdminActivities,
  type ActivityLogItem,
} from '../../api/client';

export function ActivitiesPage() {
  const [loading, setLoading] = useState(true);
  const [rows, setRows] = useState<ActivityLogItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [actionFilter, setActionFilter] = useState('');
  const pageSize = 20;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchAdminActivities({
        page,
        page_size: pageSize,
        action: actionFilter.trim() || undefined,
      });
      setRows(data.items);
      setTotal(data.total);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, [actionFilter, page]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="page">
      <div className="page-toolbar">
        <Typography.Title level={4} style={{ margin: 0 }}>
          行为日志
        </Typography.Title>
      </div>
      <div className="card filter-bar" style={{ marginBottom: 16 }}>
        <Input.Search
          placeholder="按 action 筛选"
          allowClear
          style={{ width: 240 }}
          onSearch={(v) => {
            setPage(1);
            setActionFilter(v);
          }}
        />
      </div>
      <div className="card">
        <Table
          rowKey="id"
          loading={loading}
          dataSource={rows}
          pagination={{
            current: page,
            pageSize,
            total,
            showSizeChanger: false,
            onChange: (p) => setPage(p),
          }}
          columns={[
            {
              title: '时间',
              dataIndex: 'created_at',
              width: 180,
              render: (t: string) => dayjs(t).format('YYYY-MM-DD HH:mm:ss'),
            },
            {
              title: '账号',
              dataIndex: 'actor_username',
              width: 120,
              render: (v: string | null) => v ?? '—',
            },
            { title: '动作', dataIndex: 'action', width: 140 },
            { title: '摘要', dataIndex: 'summary', ellipsis: true },
          ]}
        />
      </div>
    </div>
  );
}
