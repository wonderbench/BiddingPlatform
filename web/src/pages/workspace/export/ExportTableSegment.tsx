import { Form, Input, InputNumber } from 'antd';
import styles from '../ExportPage.module.css';
import type { SegmentProps } from './segmentTypes';

type FillKey = 'header_fill' | 'odd_row_fill' | 'even_row_fill';

const FILL_FIELDS: Array<{ label: string; key: FillKey; placeholder: string }> = [
  { label: '表头底色', key: 'header_fill', placeholder: '如 D9E2F3' },
  { label: '奇数行底色', key: 'odd_row_fill', placeholder: '可选 hex' },
  { label: '偶数行底色', key: 'even_row_fill', placeholder: '可选 hex' },
];

/** 导出配置「表格」分段：线宽与底色。 */
export function ExportTableSegment({ options, blind, onPatchOptions }: SegmentProps) {
  const ts = options.table_style;
  return (
    <div className={styles.fieldGrid}>
      <Form.Item label="外框线宽(pt)">
        <InputNumber
          min={0.25}
          max={3}
          step={0.25}
          style={{ width: '100%' }}
          value={ts?.outer_border_pt ?? 0.5}
          onChange={(v) => onPatchOptions({ table_style: { outer_border_pt: Number(v) || 0.5 } })}
        />
      </Form.Item>
      <Form.Item label="内框线宽(pt)">
        <InputNumber
          min={0.25}
          max={3}
          step={0.25}
          style={{ width: '100%' }}
          value={ts?.inner_border_pt ?? 0.5}
          onChange={(v) => onPatchOptions({ table_style: { inner_border_pt: Number(v) || 0.5 } })}
        />
      </Form.Item>
      {FILL_FIELDS.map(({ label, key, placeholder }) => (
        <Form.Item key={key} label={label}>
          <Input
            placeholder={blind ? '暗标禁用彩色' : placeholder}
            disabled={blind}
            value={ts?.[key] ?? ''}
            onChange={(e) => onPatchOptions({ table_style: { [key]: e.target.value.trim() || null } })}
          />
        </Form.Item>
      ))}
    </div>
  );
}
