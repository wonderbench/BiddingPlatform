import { Calendar } from 'antd';
import type { Dayjs } from 'dayjs';
import dayjs from 'dayjs';
import { useState } from 'react';
import styles from './ViewerDashboard.module.css';

type Props = {
  /** 日期 YYYY-MM-DD → 截标条数 */
  dots: Map<string, number>;
};

export function DeadlineCalendar({ dots }: Props) {
  const [value, setValue] = useState<Dayjs>(() => dayjs());

  return (
    <div className={styles.panel}>
      <div className={styles.panelHead}>
        <span className={styles.panelTitle}>投标日历</span>
        <span className={styles.panelMeta}>红点为截标日</span>
      </div>
      <div className={styles.calendarWrap}>
        <Calendar
          fullscreen={false}
          value={value}
          onChange={setValue}
          cellRender={(date, info) => {
            if (info.type !== 'date') return info.originNode;
            const key = date.format('YYYY-MM-DD');
            const count = dots.get(key) ?? 0;
            return (
              <div className={styles.calCell}>
                <span className={styles.calDay}>{date.date()}</span>
                {count > 0 ? <span className={styles.calDot} title={`${count} 项截标`} /> : null}
              </div>
            );
          }}
        />
      </div>
    </div>
  );
}
