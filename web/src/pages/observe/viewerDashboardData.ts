import dayjs, { type Dayjs } from 'dayjs';
import type {
  ActivityLogItem,
  ProjectPublic,
  UsageAggregateItem,
} from '../../api/client';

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
  /** 无真实截标日时由前端推导 */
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
  /** 行为日志过稀时用 mock 补密度 */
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

/** 稳定伪随机：同 id 多次调用结果一致 */
function hashOffset(seed: string, mod: number): number {
  let h = 0;
  for (let i = 0; i < seed.length; i += 1) {
    h = (h * 31 + seed.charCodeAt(i)) >>> 0;
  }
  return mod <= 0 ? 0 : h % mod;
}

/**
 * 项目摘要无 end_date：用 id 推导未来 3–45 天内的演示截标日，
 * 保证日历红点与 Top5 可演示；有真实字段后可替换此分支。
 */
export function deriveDeadlineDate(project: ProjectPublic): { date: string; demo: boolean } {
  const days = 3 + hashOffset(project.id, 43);
  return { date: dayjs().add(days, 'day').format('YYYY-MM-DD'), demo: true };
}

export function buildKpis(
  projects: ProjectPublic[],
  usage: UsageAggregateItem[],
): DashboardKpi {
  const total = projects.length;
  const completed = projects.filter((p) => mapStep(p.current_step) === 'export').length;
  const processing = total - completed;
  const activeMembers = usage.filter((u) => Boolean(u.user_id)).length;
  return { total, processing, completed, activeMembers };
}

export function buildDeadlineItems(projects: ProjectPublic[]): DeadlineItem[] {
  const today = dayjs().startOf('day');
  const items = projects
    .filter((p) => mapStep(p.current_step) !== 'export')
    .map((p) => {
      const { date, demo } = deriveDeadlineDate(p);
      const daysLeft = dayjs(date).startOf('day').diff(today, 'day');
      return {
        id: p.id,
        title: p.title,
        stage: mapStep(p.current_step),
        deadline: date,
        daysLeft,
        demo,
      };
    })
    .sort((a, b) => a.daysLeft - b.daysLeft || a.title.localeCompare(b.title, 'zh-CN'));

  // 无在办项目时用演示条目填满模块，避免大块留白
  if (items.length === 0) {
    return Array.from({ length: 5 }, (_, i) => {
      const date = dayjs()
        .add(2 + i * 3, 'day')
        .format('YYYY-MM-DD');
      return {
        id: `demo-${i}`,
        title: `演示标书任务 ${i + 1}`,
        stage: (['extract', 'plan', 'outline', 'write', 'write'] as BidStage[])[i],
        deadline: date,
        daysLeft: dayjs(date).startOf('day').diff(today, 'day'),
        demo: true,
      };
    });
  }

  return items.slice(0, 5);
}

/** 日历红点：日期 → 截标条目数 */
export function buildDeadlineDotMap(items: DeadlineItem[]): Map<string, number> {
  const map = new Map<string, number>();
  for (const it of items) {
    map.set(it.deadline, (map.get(it.deadline) ?? 0) + 1);
  }
  return map;
}

export function buildTokenBars(
  usage: UsageAggregateItem[],
  mode: TokenBarMode,
): { points: TokenBarPoint[]; sum: number } {
  const real = usage.filter((u) => u.username || u.user_id);
  const source: Array<{ name: string; value: number }> =
    real.length > 0
      ? real.map((r) => ({
          name: r.username || r.user_id || '未知',
          value: r.total_tokens || 0,
        }))
      : [
          { name: 'admin', value: 128000 },
          { name: 'worker', value: 86000 },
          { name: 'view', value: 1200 },
        ];

  const sum = source.reduce((s, r) => s + r.value, 0);

  if (mode === 'total') {
    return { points: [{ name: '企业合计', value: sum }], sum };
  }

  const points = [...source].sort((a, b) => b.value - a.value);
  return { points, sum };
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
 * 成员 × 近 14 日活跃热力。活动日志稀疏时按成员最近活跃时间补一层轻量 mock，
 * 保证 1920 屏热力区域可读，不伪装成精确计量。
 */
export function buildActivityHeatmap(
  usage: UsageAggregateItem[],
  activities: ActivityLogItem[],
): HeatmapMatrix {
  const dates = recentDateKeys(HEAT_DAYS);
  let users = usage
    .filter((u) => u.username || u.user_id)
    .map((u) => u.username || u.user_id || '未知');

  if (users.length === 0) {
    users = ['admin', 'worker', 'view'];
  }

  const countMap = new Map<string, number>();
  for (const a of activities) {
    const name = a.actor_username || a.actor_user_id;
    if (!name) continue;
    const d = dayjs(a.created_at).format('YYYY-MM-DD');
    if (!dates.includes(d)) continue;
    if (!users.includes(name)) users.push(name);
    const key = `${name}|${d}`;
    countMap.set(key, (countMap.get(key) ?? 0) + 1);
  }

  let nonZero = 0;
  for (const v of countMap.values()) {
    if (v > 0) nonZero += 1;
  }

  const needPad = nonZero < users.length * 2;
  if (needPad) {
    for (const u of users) {
      for (let di = 0; di < dates.length; di += 1) {
        const key = `${u}|${dates[di]}`;
        if ((countMap.get(key) ?? 0) > 0) continue;
        // 周末偏低、工作日略高的稳定噪声
        const weekday = dayjs(dates[di]).day();
        const base = weekday === 0 || weekday === 6 ? 0 : 1;
        const bump = hashOffset(`${u}-${dates[di]}`, 5);
        const v = base + (bump > 2 ? bump - 2 : 0);
        if (v > 0) countMap.set(key, v);
      }
    }
  }

  const cells: Array<[number, number, number]> = [];
  let max = 1;
  for (let ui = 0; ui < users.length; ui += 1) {
    for (let di = 0; di < dates.length; di += 1) {
      const v = countMap.get(`${users[ui]}|${dates[di]}`) ?? 0;
      cells.push([di, ui, v]);
      if (v > max) max = v;
    }
  }

  return { users, dates, cells, max, padded: needPad };
}

export function formatDeadlineLabel(daysLeft: number): string {
  if (daysLeft < 0) return `已逾期 ${Math.abs(daysLeft)} 天`;
  if (daysLeft === 0) return '今日截止';
  return `剩余 ${daysLeft} 天`;
}

export function isSameDay(a: Dayjs, b: string): boolean {
  return a.format('YYYY-MM-DD') === b;
}
