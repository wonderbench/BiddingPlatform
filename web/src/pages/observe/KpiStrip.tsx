import type { DashboardKpi } from './viewerDashboardData';
import styles from './ViewerDashboard.module.css';

const ITEMS: Array<{ key: keyof DashboardKpi; label: string; tone: string }> = [
  { key: 'total', label: '总业务数', tone: styles.tonePrimary },
  { key: 'processing', label: '当前处理中', tone: styles.toneWarning },
  { key: 'completed', label: '已完成', tone: styles.toneSuccess },
  { key: 'activeMembers', label: '活跃成员', tone: styles.tonePrimary },
];

type Props = {
  kpi: DashboardKpi;
  loading?: boolean;
};

export function KpiStrip({ kpi, loading }: Props) {
  return (
    <div className={styles.kpiRow}>
      {ITEMS.map((it) => (
        <div key={it.key} className={styles.kpiCard}>
          <div className={styles.kpiLabel}>{it.label}</div>
          <div className={`${styles.kpiValue} ${it.tone}`}>
            {loading ? '—' : kpi[it.key]}
          </div>
        </div>
      ))}
    </div>
  );
}
