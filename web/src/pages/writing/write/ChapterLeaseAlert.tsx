import { Alert } from 'antd';
import type { ChapterEditingBy } from '../../../api/client';
import { leaseAlertText } from './chapterLease';
import styles from './ChapterEditGuard.module.css';

/** 他人正在编辑本章：仅警示，仍可继续编辑。 */
export function ChapterLeaseAlert({ editor }: { editor: ChapterEditingBy | null }) {
  if (!editor) return null;
  return (
    <Alert
      className={styles.leaseAlert}
      type="warning"
      showIcon
      title={leaseAlertText(editor)}
    />
  );
}
