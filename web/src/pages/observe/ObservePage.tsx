import { Col, Progress, Row, Statistic, Table, Typography, message } from 'antd';
import dayjs from 'dayjs';
import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ApiError,
  fetchAdminJobsSummary,
  fetchAdminUsage,
  fetchStorageIntegrity,
  type JobSummaryItem,
  type UsageAggregateItem,
} from '../../api/client';

export function ObservePage() {
  const [loading, setLoading] = useState(true);
  const [usage, setUsage] = useState<UsageAggregateItem[]>([]);
  const [jobs, setJobs] = useState<JobSummaryItem[]>([]);
  const [integrityMissing, setIntegrityMissing] = useState<number | null>(null);
  const [heartbeat, setHeartbeat] = useState<string>('—');

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      setLoading(true);
      try {
        const [usageRes, jobsRes, integrity] = await Promise.all([
          fetchAdminUsage(),
          fetchAdminJobsSummary(),
          fetchStorageIntegrity().catch(() => null),
        ]);
        if (!cancelled) {
          setUsage(usageRes.items);
          setJobs(jobsRes.items);
          const hb = jobsRes.worker_heartbeat;
          setHeartbeat(
            hb?.at
              ? `${hb.worker_id ?? 'worker'} · ${dayjs(hb.at).format('MM-DD HH:mm')}`
              : '暂无',
          );
          setIntegrityMissing(
            integrity && typeof integrity.missing_count === 'number'
              ? integrity.missing_count
              : null,
          );
        }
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

  const totals = useMemo(() => {
    const jobCount = usage.reduce((s, r) => s + r.job_count, 0);
    const llmCalls = usage.reduce((s, r) => s + r.llm_calls, 0);
    const tokens = usage.reduce((s, r) => s + r.total_tokens, 0);
    const activeUsers = usage.filter((r) => r.user_id).length;
    const jobRows = jobs.reduce((s, r) => s + r.count, 0);
    const succeeded = jobs
      .filter((r) => r.status === 'succeeded')
      .reduce((s, r) => s + r.count, 0);
    // 成功率仅相对已结束任务，不含 pending/running
    const ended = jobs
      .filter(
        (r) =>
          r.status === 'succeeded' || r.status === 'failed' || r.status === 'cancelled',
      )
      .reduce((s, r) => s + r.count, 0);
    const successRate = ended > 0 ? Math.round((succeeded / ended) * 100) : 0;
    return { jobCount, llmCalls, tokens, activeUsers, jobRows, successRate };
  }, [usage, jobs]);

  const jobTableData = useMemo(() => {
    const map = new Map<string, { type: string; pending: number; running: number; done: number; failed: number }>();
    for (const row of jobs) {
      const key = row.type;
      const entry = map.get(key) ?? { type: key, pending: 0, running: 0, done: 0, failed: 0 };
      if (row.status === 'pending') entry.pending += row.count;
      else if (row.status === 'running') entry.running += row.count;
      else if (row.status === 'succeeded') entry.done += row.count;
      else if (row.status === 'failed') entry.failed += row.count;
      map.set(key, entry);
    }
    return [...map.values()];
  }, [jobs]);

  return (
    <div className="page">
      <div className="page-toolbar">
        <h1 className="page-title">观察面板</h1>
      </div>

      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        <Col xs={24} sm={12} lg={6}>
          <div className="card" style={{ padding: 16 }}>
            <Statistic title="活跃成员" value={totals.activeUsers} loading={loading} />
          </div>
        </Col>
        <Col xs={24} sm={12} lg={6}>
          <div className="card" style={{ padding: 16 }}>
            <Statistic title="任务合计" value={totals.jobCount} loading={loading} />
          </div>
        </Col>
        <Col xs={24} sm={12} lg={6}>
          <div className="card" style={{ padding: 16 }}>
            <Statistic title="LLM 调用" value={totals.llmCalls} loading={loading} />
          </div>
        </Col>
        <Col xs={24} sm={12} lg={6}>
          <div className="card" style={{ padding: 16 }}>
            <Statistic title="Token 合计" value={totals.tokens} loading={loading} />
          </div>
        </Col>
      </Row>

      <div className="card section-block" style={{ marginBottom: 16 }}>
        <Typography.Text type="secondary">任务成功率（已结束任务中 succeeded 占比）</Typography.Text>
        <Progress percent={totals.successRate} status="active" style={{ marginTop: 8 }} />
        <Typography.Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
          Worker 心跳：{heartbeat}
          {integrityMissing == null
            ? null
            : ` · 存储缺失 ${integrityMissing} 项`}
        </Typography.Paragraph>
      </div>

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={14}>
          <div className="card">
            <div className="section-title" style={{ marginBottom: 12 }}>
              成员用量
            </div>
            <Table
              size="small"
              rowKey={(row) => row.user_id ?? row.username ?? 'unknown'}
              loading={loading}
              dataSource={usage}
              pagination={{ pageSize: 10, showSizeChanger: false }}
              columns={[
                {
                  title: '账号',
                  dataIndex: 'username',
                  render: (v: string | null) => v ?? '—',
                },
                { title: '任务', dataIndex: 'job_count', width: 72 },
                { title: 'LLM', dataIndex: 'llm_calls', width: 72 },
                { title: 'Token', dataIndex: 'total_tokens', width: 96 },
                {
                  title: '最近活跃',
                  dataIndex: 'last_active_at',
                  width: 150,
                  render: (t: string | null) =>
                    t ? dayjs(t).format('MM-DD HH:mm') : '—',
                },
              ]}
            />
          </div>
        </Col>
        <Col xs={24} lg={10}>
          <div className="card">
            <div className="section-title" style={{ marginBottom: 12 }}>
              任务分布（按类型）
            </div>
            <Table
              size="small"
              rowKey="type"
              loading={loading}
              dataSource={jobTableData}
              pagination={false}
              columns={[
                { title: '类型', dataIndex: 'type' },
                { title: '待处理', dataIndex: 'pending', width: 64 },
                { title: '运行中', dataIndex: 'running', width: 64 },
                { title: '成功', dataIndex: 'done', width: 56 },
                { title: '失败', dataIndex: 'failed', width: 56 },
              ]}
            />
            <Typography.Paragraph type="secondary" style={{ marginTop: 16, marginBottom: 0 }}>
              <Link to="/admin/team">团队协作</Link>
            </Typography.Paragraph>
          </div>
        </Col>
      </Row>
    </div>
  );
}
