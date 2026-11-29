import { Input, Table, message } from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  fetchAdminActivities,
  type ActivityLogItem,
} from '../../api/client';

/** 行为日志表（供「团队协作」页签嵌入） */
export function ActivitiesPanel() {
  const [loading, setLoading] = useState(true);
  const [rows, setRows] = useState<ActivityLogItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [actionFilter, setActionFilter] = useState('');
  const pageSize = 20;

  // 翻页/筛选变化时在渲染期切回加载态，避免在 effect 里同步 setState
  const queryKey = `${page}|${actionFilter}`;
  const [prevQueryKey, setPrevQueryKey] = useState(queryKey);
  if (queryKey !== prevQueryKey) {
    setPrevQueryKey(queryKey);
    setLoading(true);
  }

  const load = useCallback(async () => {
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
    // 经微任务调度，保证 setState 发生在异步回调而非 effect 同步段
    void Promise.resolve().then(load);
  }, [load]);

  return (
    <>
      <div className="filter-bar" style={{ marginBottom: 16 }}>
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
    </>
  );
}
