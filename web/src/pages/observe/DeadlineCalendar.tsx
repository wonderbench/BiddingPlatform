import { Calendar, Select } from 'antd';
import type { Dayjs } from 'dayjs';
import dayjs from 'dayjs';
import { useMemo, useState } from 'react';
import styles from './ViewerDashboard.module.css';

type Props = {
  /** 日期 YYYY-MM-DD → 截标条数 */
  dots: Map<string, number>;
};

export function DeadlineCalendar({ dots }: Props) {
  const [value, setValue] = useState<Dayjs>(() => dayjs());

  const yearOptions = useMemo(() => {
    const y = dayjs().year();
    return [y - 1, y, y + 1].map((n) => ({ value: n, label: `${n}年` }));
  }, []);

  const monthOptions = useMemo(
    () =>
      Array.from({ length: 12 }, (_, i) => ({
        value: i,
        label: `${i + 1}月`,
      })),
    [],
  );

  return (
    <div className={styles.panel}>
      <div className={styles.panelHead}>
        <span className={styles.panelTitle}>投标日历</span>
        <div className={styles.calControls}>
          <Select
            size="small"
            variant="borderless"
            popupMatchSelectWidth={false}
            options={yearOptions}
            value={value.year()}
            onChange={(y) => setValue(value.year(y))}
            className={styles.calSelect}
          />
          <Select
            size="small"
            variant="borderless"
            popupMatchSelectWidth={false}
            options={monthOptions}
            value={value.month()}
            onChange={(m) => setValue(value.month(m))}
            className={styles.calSelect}
          />
        </div>
      </div>
      <div className={styles.calendarWrap}>
        <Calendar
          fullscreen={false}
          value={value}
          onChange={setValue}
          // 年月控件已上移到标题栏，隐藏默认头以让出垂直空间
          headerRender={() => null}
          // cellRender 只填 date-content；日期数字由 antd 自带，勿再画以免重影
          cellRender={(date, info) => {
            if (info.type !== 'date') return info.originNode;
            const count = dots.get(date.format('YYYY-MM-DD')) ?? 0;
            if (count <= 0) return null;
            return <span className={styles.calDot} title={`${count} 项截标`} />;
          }}
        />
      </div>
    </div>
  );
}
