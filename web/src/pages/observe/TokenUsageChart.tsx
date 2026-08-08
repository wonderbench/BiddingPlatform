import { Segmented } from 'antd';
import ReactECharts from 'echarts-for-react';
import { useMemo } from 'react';
import type { TokenBarMode, TokenBarPoint } from './viewerDashboardData';
import styles from './ViewerDashboard.module.css';

type Props = {
  mode: TokenBarMode;
  onModeChange: (mode: TokenBarMode) => void;
  points: TokenBarPoint[];
  sum: number;
  loading?: boolean;
};

function formatToken(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return String(n);
}

export function TokenUsageChart({ mode, onModeChange, points, sum, loading }: Props) {
  const option = useMemo(() => {
    const names = points.map((p) => p.name);
    const values = points.map((p) => p.value);
    return {
      color: ['#3E7BFA'],
      grid: { left: 48, right: 16, top: 28, bottom: 32, containLabel: true },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        valueFormatter: (v: number) => `${v.toLocaleString()} tokens`,
      },
      xAxis: {
        type: 'category',
        data: names,
        axisLabel: { color: '#555770', fontSize: 12, interval: 30 },
        axisLine: { lineStyle: { color: '#DADCE1' } },
      },
      yAxis: {
        type: 'value',
        axisLabel: {
          color: '#555770',
          fontSize: 12,
          formatter: (v: number) => formatToken(v),
        },
        splitLine: { lineStyle: { color: '#EBEEF5' } },
      },
      series: [
        {
          type: 'bar',
          data: values,
          barMaxWidth: mode === 'total' ? 72 : 36,
          itemStyle: { borderRadius: [4, 4, 0, 0] },
        },
      ],
    };
  }, [points, mode]);

  return (
    <div className={styles.panel}>
      <div className={styles.panelHead}>
        <div className={styles.panelHeadLeft}>
          <span className={styles.panelTitle}>Token 用量</span>
          <span className={styles.panelMeta}>合计 {formatToken(sum)}</span>
        </div>
        <Segmented
          size="small"
          value={mode}
          onChange={(v) => onModeChange(v as TokenBarMode)}
          options={[
            { label: '总量', value: 'total' },
            { label: '个人', value: 'personal' },
          ]}
        />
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
