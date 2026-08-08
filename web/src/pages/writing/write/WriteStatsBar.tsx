import { Progress } from 'antd';
import styles from './WritePage.module.css';

export type WriteStats = {
  targetWords: number;
  targetPages: number;
  generatedWords: number;
  generatedPages: number;
  leafCount: number;
  doneLeafCount: number;
  progressPct: number;
};

/** 对齐小晓：中栏目标/生成两行 + 右栏进度条与节点统计 */
export function WriteStatsBar({ stats }: { stats: WriteStats }) {
  return (
    <div className={styles.stats}>
      <div className={styles.statsWords}>
        <div className={styles.wordRow}>
          <span className={styles.statLabel}>目标</span>
          <span className={styles.statValue}>
            {stats.targetWords.toLocaleString()}
            <em>字</em>
          </span>
          <span className={styles.statValue}>
            {stats.targetPages.toLocaleString()}
            <em>页</em>
          </span>
        </div>
        <div className={styles.wordRow}>
          <span className={styles.statLabel}>生成</span>
          <span className={`${styles.statValue} ${styles.statValueAccent}`}>
            {stats.generatedWords.toLocaleString()}
            <em>字</em>
          </span>
          <span className={`${styles.statValue} ${styles.statValueAccent}`}>
            {stats.generatedPages.toLocaleString()}
            <em>页</em>
          </span>
        </div>
      </div>

      <div className={styles.statsDivider} aria-hidden />

      <div className={styles.statsProgress}>
        <Progress
          className={styles.progressBar}
          percent={stats.progressPct}
          showInfo={false}
          strokeColor="var(--color-warning)"
          trailColor="var(--color-border-ghost)"
          size={{ height: 8 }}
        />
        <div className={styles.progressMeta}>
          <span className={styles.metaItem}>
            <span className={styles.statLabel}>正文节点</span>
            <span className={`${styles.statValue} ${styles.statValueAccent}`}>
              {stats.leafCount}
            </span>
          </span>
          <span className={styles.metaItem}>
            <span className={styles.statLabel}>已生成</span>
            <span className={`${styles.statValue} ${styles.statValueAccent}`}>
              {stats.doneLeafCount}
            </span>
          </span>
          <span className={styles.metaItem}>
            <span className={styles.statLabel}>完成进度</span>
            <span className={`${styles.statValue} ${styles.statValueAccent}`}>
              {stats.progressPct}%
            </span>
          </span>
        </div>
      </div>
    </div>
  );
}
