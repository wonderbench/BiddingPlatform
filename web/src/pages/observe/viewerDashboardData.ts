import dayjs, { type Dayjs } from 'dayjs';
import isoWeek from 'dayjs/plugin/isoWeek';
import type {
  ActivityLogItem,
  AdminUserItem,
  ProjectPublic,
  UsageAggregateItem,
} from '../../api/client';

dayjs.extend(isoWeek);

export type BidStage = 'extract' | 'plan' | 'outline' | 'write' | 'export';

export type DashboardKpi = {
  total: number;
  processing: number;
  completed: number;
  activeMembers: number;
};

export type DeadlineItem = {
  id: string;
  title: string;
  stage: BidStage;
  deadline: string;
  daysLeft: number;
  /** 保留字段：现已无前端伪造截标，恒为 false */
  demo: boolean;
};

export type TokenBarMode = 'total' | 'personal';

export type TokenBarPoint = {
  name: string;
  value: number;
};

export type HeatmapMatrix = {
  users: string[];
  dates: string[];
  /** [dateIndex, userIndex, count] */
  cells: Array<[number, number, number]>;
  max: number;
  /** 历史字段：已不再补 mock，恒为 false */
  padded: boolean;
};

function mapStep(step: string): BidStage {
  if (step === 'draft') return 'extract';
  if (
    step === 'extract' ||
    step === 'plan' ||
    step === 'outline' ||
    step === 'write' ||
    step === 'export'
  ) {
    return step;
  }
  return 'extract';
}

/** 有昵称用昵称，否则用登录账号名 */
export function accountDisplayName(user: {
  username: string;
  nickname?: string | null;
}): string {
  const nick = user.nickname?.trim();
  return nick || user.username;
}

export function buildKpis(
  projects: ProjectPublic[],
  usage: UsageAggregateItem[],
  users: AdminUserItem[] = [],
): DashboardKpi {
  const total = projects.length;
  const completed = projects.filter((p) => mapStep(p.current_step) === 'export').length;
  const processing = total - completed;
  const activeMembers =
    users.length > 0
      ? users.filter((u) => u.is_active).length
      : usage.filter((u) => Boolean(u.user_id)).length;
  return { total, processing, completed, activeMembers };
}

export function buildDeadlineItems(projects: ProjectPublic[]): DeadlineItem[] {
  // 项目摘要尚无真实截标字段：不伪造日期/标题，无数据则空列表
  void projects;
  return [];
}

/** 日历红点：日期 → 截标条目数 */
export function buildDeadlineDotMap(items: DeadlineItem[]): Map<string, number> {
  const map = new Map<string, number>();
  for (const it of items) {
    map.set(it.deadline, (map.get(it.deadline) ?? 0) + 1);
  }
  return map;
}

export type WeekRange = {
  label: string;
  from: string;
  to: string;
};

/** 近 N 个自然周（周一～周日），label 为周起始日 */
export function buildRecentWeekRanges(weekCount = 8): WeekRange[] {
  const ranges: WeekRange[] = [];
  for (let i = weekCount - 1; i >= 0; i -= 1) {
    const start = dayjs().subtract(i, 'week').startOf('isoWeek');
    const end = start.endOf('isoWeek');
    ranges.push({
      label: start.format('M/D'),
      from: start.format('YYYY-MM-DDTHH:mm:ss'),
      to: end.format('YYYY-MM-DDTHH:mm:ss'),
    });
  }
  return ranges;
}

/**
 * 总量模式：按周柱；无周明细时保持真实 0，不把合计伪拆成周趋势。
 */
export function buildWeeklyTokenBars(
  weeklyRaw: TokenBarPoint[],
  _fallbackTotal: number,
): { points: TokenBarPoint[]; sum: number } {
  const points =
    weeklyRaw.length > 0
      ? weeklyRaw
      : buildRecentWeekRanges(8).map((r) => ({ name: r.label, value: 0 }));
  const sum = points.reduce((s, p) => s + p.value, 0);
  return { points, sum };
}

/** 观察看板 Token / 热力仅统计这 7 个预置业务账号 */
const STATS_ALLOWED_USERNAMES = new Set([
  'admin1',
  'admin2',
  'toubiao1',
  'toubiao2',
  'toubiao3',
  'toubiao4',
  'toubiao5',
]);

export function statsRosterUsers(users: AdminUserItem[]): AdminUserItem[] {
  return users.filter((u) => STATS_ALLOWED_USERNAMES.has(u.username));
}

export function isExcludedFromStats(
  row: Pick<UsageAggregateItem, 'user_id' | 'username'>,
  users: AdminUserItem[],
): boolean {
  if (row.username && STATS_ALLOWED_USERNAMES.has(row.username)) return false;
  if (users.length > 0 && row.user_id) {
    const matched = users.find((u) => u.id === row.user_id);
    if (matched) return !STATS_ALLOWED_USERNAMES.has(matched.username);
  }
  // username 不在白名单，或无法映射到白名单账号
  return true;
}

/** @deprecated 使用 isExcludedFromStats */
export function isViewerUsageRow(
  row: Pick<UsageAggregateItem, 'user_id' | 'username'>,
  users: AdminUserItem[],
): boolean {
  return isExcludedFromStats(row, users);
}

export function sumTokensExcludingViewers(
  items: UsageAggregateItem[],
  users: AdminUserItem[],
): number {
  return items.reduce((s, row) => {
    if (isExcludedFromStats(row, users)) return s;
    return s + (row.total_tokens || 0);
  }, 0);
}

/**
 * Token 柱图：
 * - 个人：仅 admin1/2、toubiao1–5，横轴优先昵称
 * - 总量：近周用量（由 weekly 传入，调用方已按白名单汇总）
 */
export function buildTokenBars(
  usage: UsageAggregateItem[],
  mode: TokenBarMode,
  users: AdminUserItem[] = [],
  weekly: TokenBarPoint[] = [],
): { points: TokenBarPoint[]; sum: number } {
  const roster = statsRosterUsers(users);

  const byId = new Map<string, number>();
  const byUsername = new Map<string, number>();
  for (const row of usage) {
    if (isExcludedFromStats(row, users)) continue;
    const tokens = row.total_tokens || 0;
    if (row.user_id) byId.set(row.user_id, tokens);
    if (row.username) byUsername.set(row.username, tokens);
  }

  const source: TokenBarPoint[] =
    roster.length > 0
      ? roster.map((u) => ({
          name: accountDisplayName(u),
          value: byId.get(u.id) ?? byUsername.get(u.username) ?? 0,
        }))
      : [...STATS_ALLOWED_USERNAMES].map((name) => ({
          name,
          value: byUsername.get(name) ?? 0,
        }));

  const memberSum = source.reduce((s, r) => s + r.value, 0);

  if (mode === 'total') {
    return buildWeeklyTokenBars(weekly, memberSum);
  }

  const points = [...source].sort(
    (a, b) => b.value - a.value || a.name.localeCompare(b.name, 'zh-CN'),
  );
  return { points, sum: memberSum };
}

const HEAT_DAYS = 14;

function recentDateKeys(count: number): string[] {
  const out: string[] = [];
  for (let i = count - 1; i >= 0; i -= 1) {
    out.push(dayjs().subtract(i, 'day').format('YYYY-MM-DD'));
  }
  return out;
}

/**
 * 成员 × 近 14 日活跃热力（不含 viewer）。
 * 仅统计真实活动日志，稀疏时保持空/低密度，不补伪数据。
 */
export function buildActivityHeatmap(
  _usage: UsageAggregateItem[],
  activities: ActivityLogItem[],
  users: AdminUserItem[] = [],
): HeatmapMatrix {
  const dates = recentDateKeys(HEAT_DAYS);
  const rosterUsers = statsRosterUsers(users);
  const allowedKeys = new Set(rosterUsers.map((u) => u.username));
  // 无用户表时仍按白名单 username 过滤活动
  if (allowedKeys.size === 0) {
    for (const name of STATS_ALLOWED_USERNAMES) allowedKeys.add(name);
  }

  const roster =
    rosterUsers.length > 0
      ? rosterUsers.map((u) => ({
          key: u.username,
          label: accountDisplayName(u),
        }))
      : [...STATS_ALLOWED_USERNAMES].map((name) => ({ key: name, label: name }));

  let rows = roster;

  const countMap = new Map<string, number>();
  for (const a of activities) {
    const name = a.actor_username || a.actor_user_id;
    if (!name || !allowedKeys.has(name)) continue;
    const d = dayjs(a.created_at).format('YYYY-MM-DD');
    if (!dates.includes(d)) continue;
    if (!rows.some((r) => r.key === name)) {
      rows = [...rows, { key: name, label: name }];
    }
    const key = `${name}|${d}`;
    countMap.set(key, (countMap.get(key) ?? 0) + 1);
  }

  const labels = rows.map((r) => r.label);
  const cells: Array<[number, number, number]> = [];
  let max = 1;
  for (let ui = 0; ui < rows.length; ui += 1) {
    for (let di = 0; di < dates.length; di += 1) {
      const v = countMap.get(`${rows[ui].key}|${dates[di]}`) ?? 0;
      cells.push([di, ui, v]);
      if (v > max) max = v;
    }
  }

  return { users: labels, dates, cells, max, padded: false };
}

export function formatDeadlineLabel(daysLeft: number): string {
  if (daysLeft < 0) return `已逾期 ${Math.abs(daysLeft)} 天`;
  if (daysLeft === 0) return '今日截止';
  return `剩余 ${daysLeft} 天`;
}

export function isSameDay(a: Dayjs, b: string): boolean {
  return a.format('YYYY-MM-DD') === b;
}
