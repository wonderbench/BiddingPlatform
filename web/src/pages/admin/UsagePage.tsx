import { Table, Typography, message } from 'antd';
import dayjs from 'dayjs';
import { useEffect, useState } from 'react';
import {
  ApiError,
  fetchAdminUsage,
  type UsageAggregateItem,
} from '../../api/client';

export function UsagePage() {
  const [loading, setLoading] = useState(true);
  const [rows, setRows] = useState<UsageAggregateItem[]>([]);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      setLoading(true);
      try {
        const data = await fetchAdminUsage();
        if (!cancelled) setRows(data.items);
      } catch (err) {
        if (!cancelled) {
          message.error(err instanceof ApiError ? err.message : '加载失败');
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="page">
      <div className="page-toolbar">
        <Typography.Title level={4} style={{ margin: 0 }}>
          成员用量
        </Typography.Title>
      </div>
      <div className="card">
        <Table
          rowKey={(row) => row.user_id ?? row.username ?? 'unknown'}
          loading={loading}
          dataSource={rows}
          pagination={{ pageSize: 20, showSizeChanger: false }}
          columns={[
            {
              title: '账号',
              dataIndex: 'username',
              render: (v: string | null) => v ?? '—',
            },
            { title: '任务数', dataIndex: 'job_count', width: 100 },
            { title: 'LLM 调用', dataIndex: 'llm_calls', width: 110 },
            { title: 'Token 合计', dataIndex: 'total_tokens', width: 120 },
            {
              title: '最近活跃',
              dataIndex: 'last_active_at',
              width: 180,
              render: (t: string | null) =>
                t ? dayjs(t).format('YYYY-MM-DD HH:mm') : '—',
            },
          ]}
        />
      </div>
    </div>
  );
}
