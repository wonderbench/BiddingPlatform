import {
  formatDeadlineLabel,
  type DeadlineItem,
} from './viewerDashboardData';
import styles from './ViewerDashboard.module.css';

const STAGE_LABEL: Record<DeadlineItem['stage'], string> = {
  extract: '解析',
  plan: '规划',
  outline: '目录',
  write: '撰写',
  export: '导出',
};

type Props = {
  items: DeadlineItem[];
  loading?: boolean;
};

export function DeadlineTop5({ items, loading }: Props) {
  const showMock = items.some((it) => it.demo);

  return (
    <div className={styles.panel}>
      <div className={styles.panelHead}>
        <span className={styles.panelTitle}>倒计时工作</span>
        <span className={styles.panelMeta}>{showMock ? 'Mock · 前五项' : '前五项'}</span>
      </div>
      {loading ? (
        <div className={styles.emptyHint}>加载中…</div>
      ) : (
        <ul className={styles.deadlineList}>
          {items.map((it, idx) => (
            <li key={it.id} className={styles.deadlineItem}>
              <span className={styles.deadlineRank}>{idx + 1}</span>
              <span className={styles.deadlineTitle} title={it.title}>
                {it.title}
              </span>
              <span className={styles.deadlineStage}>{STAGE_LABEL[it.stage]}</span>
              <span className={styles.deadlineDate}>{it.deadline}</span>
              <span
                className={`${styles.deadlineCountdown} ${
                  it.daysLeft <= 3 ? styles.countdownUrgent : ''
                }`}
              >
                {formatDeadlineLabel(it.daysLeft)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
