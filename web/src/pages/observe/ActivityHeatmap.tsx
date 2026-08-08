import ReactECharts from 'echarts-for-react';
import { useMemo } from 'react';
import type { HeatmapMatrix } from './viewerDashboardData';
import styles from './ViewerDashboard.module.css';

type Props = {
  matrix: HeatmapMatrix;
  loading?: boolean;
};

export function ActivityHeatmap({ matrix, loading }: Props) {
  const option = useMemo(() => {
    const dateLabels = matrix.dates.map((d) => d.slice(5));
    return {
      tooltip: {
        position: 'top',
        formatter: (p: { data?: [number, number, number] }) => {
          const cell = p.data;
          if (!cell) return '';
          const [di, ui, v] = cell;
          return `${matrix.users[ui]} · ${matrix.dates[di]}<br/>活跃 ${v}`;
        },
      },
      grid: { left: 72, right: 16, top: 16, bottom: 48, containLabel: false },
      xAxis: {
        type: 'category',
        data: dateLabels,
        splitArea: { show: true },
        axisLabel: { color: '#555770', fontSize: 11 },
        axisLine: { show: false },
        axisTick: { show: false },
      },
      yAxis: {
        type: 'category',
        data: matrix.users,
        splitArea: { show: true },
        axisLabel: { color: '#555770', fontSize: 12 },
        axisLine: { show: false },
        axisTick: { show: false },
      },
      visualMap: {
        min: 0,
        max: Math.max(matrix.max, 1),
        calculable: false,
        orient: 'horizontal',
        left: 'center',
        bottom: 4,
        itemWidth: 12,
        itemHeight: 80,
        inRange: {
          color: ['#F5F7FA', '#BFD2FF', '#3E7BFA', '#1D51BC'],
        },
        textStyle: { color: '#555770', fontSize: 11 },
      },
      series: [
        {
          type: 'heatmap',
          data: matrix.cells,
          label: { show: false },
          emphasis: {
            itemStyle: { shadowBlur: 6, shadowColor: 'rgba(0,0,0,0.12)' },
          },
        },
      ],
    };
  }, [matrix]);

  return (
    <div className={styles.panel}>
      <div className={styles.panelHead}>
        <span className={styles.panelTitle}>成员活跃指数</span>
        <span className={styles.panelMeta}>近 14 日</span>
      </div>
      <div className={styles.chartBody}>
        {loading ? (
          <div className={styles.emptyHint}>加载中…</div>
        ) : (
          <ReactECharts option={option} style={{ height: '100%', width: '100%' }} opts={{ renderer: 'canvas' }} />
        )}
      </div>
    </div>
  );
}
