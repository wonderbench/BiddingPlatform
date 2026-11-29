import { Form, InputNumber, Select, Typography } from 'antd';
import type { HeadingStyleOptions } from '../../../api/generated/models/headingStyleOptions';
import styles from '../ExportPage.module.css';
import type { SegmentProps } from './segmentTypes';

const FONT_OPTIONS = ['宋体', '黑体', '仿宋', '楷体'].map((v) => ({ value: v, label: v }));
const HEADING_FONT_OPTIONS = [{ value: '', label: '同正文' }, ...FONT_OPTIONS];

function HeadingRow({
  label,
  value,
  blind,
  onChange,
}: {
  label: string;
  value: HeadingStyleOptions | undefined;
  blind: boolean;
  onChange: (next: HeadingStyleOptions) => void;
}) {
  return (
    <div className={styles.headingRow}>
      <Typography.Text className={styles.headingLabel}>{label}</Typography.Text>
      <Select
        size="small"
        disabled={blind}
        value={value?.font_cn ?? ''}
        options={HEADING_FONT_OPTIONS}
        onChange={(v) => onChange({ ...value, font_cn: v ? (v as HeadingStyleOptions['font_cn']) : null })}
      />
      <InputNumber
        size="small"
        min={9}
        max={42}
        style={{ width: '100%' }}
        value={value?.size_pt ?? undefined}
        onChange={(v) => onChange({ ...value, size_pt: Number(v) || null })}
      />
      <Select
        size="small"
        value={value?.align ?? 'left'}
        options={[
          { value: 'left', label: '左' },
          { value: 'center', label: '中' },
        ]}
        onChange={(align) => onChange({ ...value, align })}
      />
    </div>
  );
}

/** 导出配置「正文」分段：字体、字号、行距与 H1–H3 标题样式。 */
export function ExportBodySegment({ options, blind, onPatchOptions }: SegmentProps) {
  const hs = options.heading_styles;
  const patchHeading = (key: 'h1' | 'h2' | 'h3', next: HeadingStyleOptions) => {
    onPatchOptions({ heading_styles: { [key]: next } });
  };
  return (
    <>
      <div className={styles.fieldGrid}>
        <Form.Item label="中文字体">
          <Select
            value={options.font_cn ?? '宋体'}
            disabled={blind}
            options={FONT_OPTIONS}
            onChange={(font_cn) => onPatchOptions({ font_cn })}
          />
        </Form.Item>
        <Form.Item label="正文字号(pt)">
          <Select
            value={options.body_font_size_pt ?? 12}
            disabled={blind}
            options={[10.5, 12, 14, 16].map((v) => ({ value: v, label: String(v) }))}
            onChange={(body_font_size_pt) => onPatchOptions({ body_font_size_pt })}
          />
        </Form.Item>
        <Form.Item label="行距">
          <Select
            value={options.line_height ?? 1.25}
            options={[
              { value: 1.25, label: '1.25 倍' },
              { value: 1.5, label: '1.5 倍' },
              { value: 1.0, label: '单倍' },
              { value: 2.0, label: '2 倍' },
            ]}
            onChange={(line_height) => onPatchOptions({ line_height })}
          />
        </Form.Item>
      </div>
      <Typography.Text type="secondary" className={styles.subLabel}>
        标题 H1–H3（字号 pt · 对齐；字体默认同正文）
      </Typography.Text>
      <div className={styles.headingBlock}>
        <HeadingRow label="H1" value={hs?.h1} blind={blind} onChange={(n) => patchHeading('h1', n)} />
        <HeadingRow label="H2" value={hs?.h2} blind={blind} onChange={(n) => patchHeading('h2', n)} />
        <HeadingRow label="H3" value={hs?.h3} blind={blind} onChange={(n) => patchHeading('h3', n)} />
      </div>
    </>
  );
}
