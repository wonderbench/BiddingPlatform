import { CheckOutlined } from '@ant-design/icons';
import { Button, Modal, Slider } from 'antd';
import { useEffect, useMemo, useState } from 'react';
import styles from './LengthPresetModal.module.css';

export type WordLengthMode = 'fixed' | 'smart';

export type LengthPresetValue = {
  word_length_mode: WordLengthMode;
  segment_word_count: number;
};

export const DEFAULT_SEGMENT_WORDS = 1200;
export const PAGE_WORDS = 625;

type GearBand = {
  key: string;
  title: string;
  badge?: string;
  min: number;
  max: number;
  step: number;
  /** 滑轨底标：仅原档位，不随 step 增密 */
  marks: number[];
};

/** 小 100 / 中 200 / 大 300 步进可拖选；底标仅保留原档位数字，不按步进密铺 */
const BANDS: GearBand[] = [
  { key: 'small', title: '精致小页数', min: 300, max: 900, step: 100, marks: [300, 600, 900] },
  {
    key: 'medium',
    title: '常规中篇幅',
    min: 1200,
    max: 4500,
    step: 200,
    marks: [1200, 1800, 2700, 3600, 4500],
  },
  {
    key: 'large',
    title: '丰富大篇幅',
    badge: '大稿',
    min: 5400,
    max: 9900,
    step: 300,
    marks: [5400, 6300, 7200, 8100, 9000, 9900],
  },
];

function inBand(n: number, b: GearBand): boolean {
  return n >= b.min && n <= b.max;
}

function snapToBand(n: number, b: GearBand): number {
  const raw = Math.round((n - b.min) / b.step) * b.step + b.min;
  return Math.max(b.min, Math.min(b.max, raw));
}

function normalizeSegment(n: number): number {
  for (const b of BANDS) {
    if (inBand(n, b)) return snapToBand(n, b);
  }
  return DEFAULT_SEGMENT_WORDS;
}

type Props = {
  open: boolean;
  confirmLoading?: boolean;
  leafCount: number;
  initialMode?: WordLengthMode;
  initialSegmentWords?: number;
  onCancel: () => void;
  onOk: (value: LengthPresetValue) => void;
};

/**
 * Step3→4：预设篇幅（区间滑轨步进；智能分配按评分权重，无会员锁）。
 */
export function LengthPresetModal({
  open,
  confirmLoading,
  leafCount,
  initialMode = 'smart',
  initialSegmentWords = DEFAULT_SEGMENT_WORDS,
  onCancel,
  onOk,
}: Props) {
  const [mode, setMode] = useState<WordLengthMode>(initialMode);
  const [segment, setSegment] = useState(initialSegmentWords);

  useEffect(() => {
    if (!open) return;
    setMode(initialMode);
    setSegment(normalizeSegment(initialSegmentWords));
  }, [open, initialMode, initialSegmentWords]);

  const estWords = useMemo(() => {
    if (leafCount <= 0) return 0;
    if (mode === 'smart') return leafCount * DEFAULT_SEGMENT_WORDS;
    return leafCount * segment;
  }, [leafCount, mode, segment]);

  const estPages = estWords <= 0 ? 0 : Math.ceil(estWords / PAGE_WORDS);

  const prediction =
    mode === 'smart'
      ? '智能分配：按评分项权重规划各段字数；全文预估以确认后的目录数据为准。'
      : `固定单段 ${segment} 字 × ${leafCount} 个正文节点 ≈ ${estWords.toLocaleString()} 字 / ${estPages} 页。`;

  const pickFixed = (n: number) => {
    setMode('fixed');
    setSegment(n);
  };

  return (
    <Modal
      open={open}
      title={<div className={styles.title}>预设篇幅</div>}
      onCancel={onCancel}
      width={720}
      destroyOnClose
      footer={[
        <Button key="cancel" onClick={onCancel} disabled={confirmLoading}>
          取消
        </Button>,
        <Button
          key="ok"
          type="primary"
          loading={confirmLoading}
          onClick={() =>
            onOk({
              word_length_mode: mode,
              segment_word_count: mode === 'smart' ? DEFAULT_SEGMENT_WORDS : segment,
            })
          }
        >
          确认
        </Button>,
      ]}
    >
      <div className={styles.body}>
        <section className={styles.group}>
          <div className={styles.groupHead}>
            <span className={styles.groupTitle}>智能分配</span>
            <span className={styles.badge}>推荐</span>
          </div>
          <button
            type="button"
            className={`${styles.smartCard}${mode === 'smart' ? ` ${styles.smartCardActive}` : ''}`}
            onClick={() => setMode('smart')}
          >
            <span>智能分配</span>
            <span className={styles.smartHint}>按评分权重规划各段字数</span>
            {mode === 'smart' ? <CheckOutlined className={styles.gearCheck} /> : null}
          </button>
        </section>

        {BANDS.map((b) => {
          const active = mode === 'fixed' && inBand(segment, b);
          const value = active ? segment : b.min;
          const marks = Object.fromEntries(b.marks.map((n) => [n, String(n)]));
          return (
            <section key={b.key} className={styles.group}>
              <div className={styles.groupHead}>
                <span className={styles.groupTitle}>{b.title}</span>
                {b.badge ? <span className={styles.badge}>{b.badge}</span> : null}
                {active ? (
                  <span className={styles.current}>每段 {segment} 字</span>
                ) : null}
              </div>
              <div className={`${styles.sliderWrap}${active ? ` ${styles.sliderWrapActive}` : ''}`}>
                <Slider
                  min={b.min}
                  max={b.max}
                  step={b.step}
                  marks={marks}
                  dots={false}
                  tooltip={{ formatter: (v) => `每段${v ?? b.min}字` }}
                  value={value}
                  onChange={(v) => pickFixed(Number(v))}
                />
              </div>
            </section>
          );
        })}

        <div className={styles.predict}>
          <div className={styles.predictTitle}>篇幅预测</div>
          <div className={styles.predictBody}>{prediction}</div>
        </div>
      </div>
    </Modal>
  );
}
