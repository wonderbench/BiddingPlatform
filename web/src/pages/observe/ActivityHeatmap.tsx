import { Slider } from 'antd';
import ReactECharts from 'echarts-for-react';
import { useMemo, useState } from 'react';
import type { HeatmapMatrix } from './viewerDashboardData';
import styles from './ViewerDashboard.module.css';

type Props = {
  matrix: HeatmapMatrix;
  loading?: boolean;
};

export function ActivityHeatmap({ matrix, loading }: Props) {
  const max = Math.max(matrix.max, 1);
  const [range, setRange] = useState<[number, number]>([0, max]);

  // 数据最大值变化时在渲染期重置滑块范围
  const [prevMax, setPrevMax] = useState(max);
  if (max !== prevMax) {
    setPrevMax(max);
    setRange([0, max]);
  }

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
      grid: { left: 72, right: 16, top: 8, bottom: 28, containLabel: false },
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
      // 色阶控件在标题旁 Slider；此处仅驱动着色
      visualMap: {
        show: false,
        min: range[0],
        max: range[1],
        inRange: {
          color: ['#F5F7FA', '#BFD2FF', '#3E7BFA', '#1D51BC'],
        },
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
  }, [matrix, range]);

  return (
    <div className={styles.panel}>
      <div className={styles.panelHead}>
        <div className={styles.panelHeadLeft}>
          <span className={styles.panelTitle}>成员活跃指数</span>
          <div className={styles.heatLegendControl} title="拖动两端选择活跃区间">
            <Slider
              range
              min={0}
              max={max}
              step={1}
              value={range}
              onChange={(v) => setRange(v as [number, number])}
              tooltip={{ formatter: (v) => (v == null ? '' : `活跃 ${v}`) }}
              className={styles.heatLegendSlider}
            />
          </div>
        </div>
        <span className={styles.panelMeta}>近 14 日</span>
      </div>
      <div className={styles.chartBody}>
        {loading ? (
          <div className={styles.emptyHint}>加载中…</div>
        ) : (
          <ReactECharts
            option={option}
            notMerge
            style={{ height: '100%', width: '100%' }}
            opts={{ renderer: 'canvas' }}
          />
        )}
      </div>
    </div>
  );
}
