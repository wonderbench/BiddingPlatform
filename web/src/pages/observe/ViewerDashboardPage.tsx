import { App } from 'antd';
import dayjs from 'dayjs';
import { useEffect, useMemo, useState } from 'react';
import {
  ApiError,
  fetchAdminActivities,
  fetchAdminUsage,
  listProjects,
  type ActivityLogItem,
  type ProjectPublic,
  type UsageAggregateItem,
} from '../../api/client';
import { ActivityHeatmap } from './ActivityHeatmap';
import { DeadlineCalendar } from './DeadlineCalendar';
import { DeadlineTop5 } from './DeadlineTop5';
import { KpiStrip } from './KpiStrip';
import { TokenUsageChart } from './TokenUsageChart';
import styles from './ViewerDashboard.module.css';
import {
  buildActivityHeatmap,
  buildDeadlineDotMap,
  buildDeadlineItems,
  buildKpis,
  buildTokenBars,
  type TokenBarMode,
} from './viewerDashboardData';

/** 观察端唯一首页：KPI + 倒计时 + 日历 + Token 柱图 + 活跃热力 */
export function ViewerDashboardPage() {
  const { message } = App.useApp();
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [projects, setProjects] = useState<ProjectPublic[]>([]);
  const [usage, setUsage] = useState<UsageAggregateItem[]>([]);
  const [activities, setActivities] = useState<ActivityLogItem[]>([]);
  const [tokenMode, setTokenMode] = useState<TokenBarMode>('personal');

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      setLoading(true);
      try {
        const from = dayjs().subtract(14, 'day').startOf('day').toISOString();
        const [projectList, usageRes, activityRes] = await Promise.all([
          listProjects(),
          fetchAdminUsage(),
          fetchAdminActivities({ from, page: 1, page_size: 200 }),
        ]);
        if (cancelled) return;
        setProjects(projectList);
        setUsage(usageRes.items);
        setActivities(activityRes.items);
        setLoadError(null);
      } catch (err) {
        if (!cancelled) {
          const msg = err instanceof ApiError ? err.message : '加载失败';
          setLoadError(msg);
          message.error(msg);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [message]);

  const kpi = useMemo(() => buildKpis(projects, usage), [projects, usage]);
  const deadlines = useMemo(() => buildDeadlineItems(projects), [projects]);
  const dots = useMemo(() => buildDeadlineDotMap(deadlines), [deadlines]);
  const tokenBars = useMemo(() => buildTokenBars(usage, tokenMode), [usage, tokenMode]);
  const heatmap = useMemo(() => buildActivityHeatmap(usage, activities), [usage, activities]);

  return (
    <div className={styles.root}>
      {loadError ? <div className={styles.errorBanner}>{loadError}</div> : null}
      <div className={styles.grid}>
        <KpiStrip kpi={kpi} loading={loading} />
        <DeadlineTop5 items={deadlines} loading={loading} />
        <DeadlineCalendar dots={dots} />
        <TokenUsageChart
          mode={tokenMode}
          onModeChange={setTokenMode}
          points={tokenBars.points}
          sum={tokenBars.sum}
          loading={loading}
        />
        <ActivityHeatmap matrix={heatmap} loading={loading} />
      </div>
    </div>
  );
}
