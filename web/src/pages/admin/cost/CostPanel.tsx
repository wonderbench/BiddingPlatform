import { Alert, Button, DatePicker, Empty, Table, Tag } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useCallback, useEffect, useState } from 'react';
import { ApiError, fetchCostReport, type CostReportData, type ProjectCostItem } from '../../../api/client';
import { useAuth } from '../../../contexts/useAuth';
import styles from './CostPanel.module.css';
import { CostDetailDrawer } from './CostDetailDrawer';
import { compareCost, formatCny, formatTokens, operationLabel } from './costFormat';
import { ModelPricePanel } from './ModelPricePanel';

const { RangePicker } = DatePicker;

/** 成本页签：单份标书成本基线 + 项目成本表 + 模型单价。 */
export function CostPanel() {
  const { user } = useAuth();
  const isAdmin = user?.role === 'admin';
  const [range, setRange] = useState<[Dayjs, Dayjs]>([dayjs().subtract(30, 'day').startOf('day'), dayjs().endOf('day')]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<CostReportData | null>(null);
  const [active, setActive] = useState<ProjectCostItem | null>(null);

  // 区间变化时在渲染期切回加载态，避免在 effect 里同步 setState
  const [prevRange, setPrevRange] = useState(range);
  if (range !== prevRange) {
    setPrevRange(range);
    setLoading(true);
    setError(null);
  }

  const fetchReport = useCallback(async () => {
    try {
      setReport(
        await fetchCostReport({
          from: range[0].format('YYYY-MM-DDTHH:mm:ss'),
          to: range[1].format('YYYY-MM-DDTHH:mm:ss'),
        }),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '成本报表加载失败');
    } finally {
      setLoading(false);
    }
  }, [range]);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    await fetchReport();
  }, [fetchReport]);

  useEffect(() => {
    // 经微任务调度，保证 setState 发生在异步回调而非 effect 同步段
    void Promise.resolve().then(fetchReport);
  }, [fetchReport]);

  const base = report?.baseline;

  return (
    <>
      <div className={styles.toolbar}>
        <RangePicker
          value={range}
          allowClear={false}
          onChange={(v) => {
            if (v?.[0] && v[1]) setRange([v[0].startOf('day'), v[1].endOf('day')]);
          }}
        />
        <Button onClick={() => void load()} loading={loading}>
          刷新
        </Button>
      </div>

      {error ? (
        <Alert
          type="error"
          showIcon
          message={error}
          action={<Button size="small" onClick={() => void load()}>重试</Button>}
        />
      ) : (
        <>
          {report && report.unpriced_models.length > 0 && (
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 16 }}
              message={`以下模型尚未配置单价，相关成本显示为「未定价」：${report.unpriced_models.join('、')}`}
            />
          )}
          <div className={styles.cards}>
            <div className={styles.card}>
              <div className={styles.cardLabel}>单份标书成本（中位数）</div>
              <div className={styles.cardValue}>{formatCny(base?.median_cny ?? null)}</div>
            </div>
            <div className={styles.card}>
              <div className={styles.cardLabel}>单份标书成本（P90）</div>
              <div className={styles.cardValue}>{formatCny(base?.p90_cny ?? null)}</div>
            </div>
            <div className={styles.card}>
              <div className={styles.cardLabel}>计入项目数</div>
              <div className={styles.cardValue}>{base?.project_count ?? 0}</div>
              <div className={styles.cardHint}>
                区间内首次导出成功的项目
                {base && base.excluded_unpriced_count > 0 ? `；另 ${base.excluded_unpriced_count} 个因未定价未计入` : ''}
              </div>
            </div>
          </div>

          <Table<ProjectCostItem>
            rowKey="project_id"
            size="middle"
            loading={loading}
            dataSource={report?.projects ?? []}
            locale={{ emptyText: <Empty description="所选区间内暂无项目用量" /> }}
            pagination={{ pageSize: 20, showSizeChanger: false }}
            onRow={(row) => ({ onClick: () => setActive(row), className: styles.link })}
            columns={[
              {
                title: '项目',
                dataIndex: 'title',
                ellipsis: true,
                render: (_: string | null, row) => row.title ?? row.project_id.slice(0, 8),
              },
              { title: '负责人', dataIndex: 'owner_username', width: 110, render: (v: string | null) => v ?? '—' },
              {
                title: '预估成本',
                dataIndex: 'est_cost_cny',
                width: 150,
                defaultSortOrder: 'descend',
                sorter: (a, b, sortOrder) => {
                  const result = compareCost(a.est_cost_cny, b.est_cost_cny);
                  // antd 降序会整体取反，未定价行需预先反号才能始终排在已定价之后
                  const hasUnpriced = a.est_cost_cny === null || b.est_cost_cny === null;
                  return hasUnpriced && sortOrder === 'descend' ? -result : result;
                },
                render: (v: number | null, row) => (
                  <span className={row.over_budget ? styles.over : undefined}>
                    {formatCny(v)}
                    {row.cost_status === 'partial' && <Tag style={{ marginLeft: 6 }}>部分未定价</Tag>}
                    {row.over_budget && <Tag color="error" style={{ marginLeft: 6 }}>超预算</Tag>}
                  </span>
                ),
              },
              {
                title: 'Token',
                dataIndex: 'total_tokens',
                width: 110,
                sorter: (a, b) => a.total_tokens - b.total_tokens,
                render: (v: number) => formatTokens(v),
              },
              {
                title: '主要环节',
                dataIndex: 'top_operation',
                width: 130,
                render: (v: string | null) => operationLabel(v),
              },
              {
                title: '已导出',
                dataIndex: 'reached_export',
                width: 80,
                render: (v: boolean) => (v ? '是' : '否'),
              },
            ]}
          />
        </>
      )}

      <ModelPricePanel isAdmin={isAdmin} onChanged={() => void load()} />

      <CostDetailDrawer
        project={active}
        isAdmin={isAdmin}
        onClose={() => setActive(null)}
        onBudgetSaved={() => {
          setActive(null);
          void load();
        }}
      />
    </>
  );
}
