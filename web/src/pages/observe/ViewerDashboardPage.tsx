import { App } from 'antd';
import dayjs from 'dayjs';
import { useEffect, useMemo, useState } from 'react';
import {
  ApiError,
  fetchAdminActivities,
  fetchAdminUsage,
  listAdminUsers,
  listProjects,
  type ActivityLogItem,
  type AdminUserItem,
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
  buildRecentWeekRanges,
  buildTokenBars,
  sumTokensExcludingViewers,
  type TokenBarMode,
  type TokenBarPoint,
} from './viewerDashboardData';

/** 观察端唯一首页：KPI + 倒计时 + 日历 + Token 柱图 + 活跃热力 */
export function ViewerDashboardPage() {
  const { message } = App.useApp();
  const [loading, setLoading] = useState(true);
  const [projects, setProjects] = useState<ProjectPublic[]>([]);
  const [users, setUsers] = useState<AdminUserItem[]>([]);
  const [usage, setUsage] = useState<UsageAggregateItem[]>([]);
  const [weeklyUsage, setWeeklyUsage] = useState<TokenBarPoint[]>([]);
  const [activities, setActivities] = useState<ActivityLogItem[]>([]);
  const [tokenMode, setTokenMode] = useState<TokenBarMode>('total');

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      setLoading(true);
      try {
        // 分接口拉取：单接口失败只 toast，不阻断其它模块；page_size ≤ 100
        const from = dayjs().subtract(14, 'day').startOf('day').format('YYYY-MM-DDTHH:mm:ss');
        const weekRanges = buildRecentWeekRanges(8);
        const [projectRes, usersRes, usageRes, activityRes, ...weekRes] = await Promise.allSettled([
          listProjects(),
          listAdminUsers(),
          fetchAdminUsage(),
          fetchAdminActivities({ from, page: 1, page_size: 100 }),
          ...weekRanges.map((w) => fetchAdminUsage({ from: w.from, to: w.to })),
        ]);
        if (cancelled) return;

        if (projectRes.status === 'fulfilled') {
          setProjects(projectRes.value);
        } else {
          message.error(
            projectRes.reason instanceof ApiError ? projectRes.reason.message : '项目加载失败',
          );
        }
        if (usersRes.status === 'fulfilled') {
          setUsers(usersRes.value);
        } else {
          message.error(
            usersRes.reason instanceof ApiError ? usersRes.reason.message : '成员加载失败',
          );
        }
        const memberList = usersRes.status === 'fulfilled' ? usersRes.value : [];
        if (usageRes.status === 'fulfilled') {
          setUsage(usageRes.value.items);
        } else {
          message.error(
            usageRes.reason instanceof ApiError ? usageRes.reason.message : '用量加载失败',
          );
        }
        if (activityRes.status === 'fulfilled') {
          setActivities(activityRes.value.items);
        } else {
          message.error(
            activityRes.reason instanceof ApiError
              ? activityRes.reason.message
              : '活跃日志加载失败',
          );
        }
        setWeeklyUsage(
          weekRanges.map((w, i) => {
            const res = weekRes[i];
            const value =
              res?.status === 'fulfilled'
                ? sumTokensExcludingViewers(res.value.items, memberList)
                : 0;
            return { name: w.label, value };
          }),
        );
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [message]);

  const kpi = useMemo(() => buildKpis(projects, usage, users), [projects, usage, users]);
  const deadlines = useMemo(() => buildDeadlineItems(projects), [projects]);
  const dots = useMemo(() => buildDeadlineDotMap(deadlines), [deadlines]);
  const tokenBars = useMemo(
    () => buildTokenBars(usage, tokenMode, users, weeklyUsage),
    [usage, tokenMode, users, weeklyUsage],
  );
  const heatmap = useMemo(
    () => buildActivityHeatmap(usage, activities, users),
    [usage, activities, users],
  );

  return (
    <div className={styles.root}>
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
