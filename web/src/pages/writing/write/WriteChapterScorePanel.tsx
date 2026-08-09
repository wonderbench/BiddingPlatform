import { Tag } from 'antd';
import {
  responseLevelLabel,
  type ScoreResponseHit,
  type ScoreResponseLevel,
} from '../../../utils/scoreResponseScan';
import type { ScoreItem } from '../../../utils/scoreItems';
import styles from './WritePage.module.css';

function levelTagColor(level: ScoreResponseLevel): string {
  switch (level) {
    case 'covered':
      return 'success';
    case 'weak':
      return 'warning';
    case 'missing':
      return 'error';
    default:
      return 'default';
  }
}

export function WriteChapterScorePanel({
  scoreItems,
  hits,
}: {
  scoreItems: ScoreItem[];
  hits: ScoreResponseHit[];
}) {
  return (
    <div className={styles.editorField}>
      <div className={styles.editorFieldLabel}>评分点对照</div>
      <div className={styles.scoreList}>
        {scoreItems.length === 0 ? (
          <span className={styles.scoreEmpty}>本章未映射评分点</span>
        ) : (
          hits.map((hit) => (
            <div key={hit.item.id} className={styles.scoreItem}>
              <div className={styles.scoreItemHead}>
                <span>{hit.item.name}</span>
                <Tag color={levelTagColor(hit.level)} bordered={false}>
                  {responseLevelLabel(hit.level)}
                </Tag>
              </div>
              {(hit.item.detail || '').trim() ? (
                <div className={styles.scoreItemDetail}>{hit.item.detail}</div>
              ) : null}
            </div>
          ))
        )}
      </div>
    </div>
  );
}
