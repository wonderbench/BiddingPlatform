import { Form, Input, InputNumber, Select, Switch } from 'antd';
import { patchMargins } from '../exportPresets';
import styles from '../ExportPage.module.css';
import type { SegmentProps } from './segmentTypes';

type MarginSide = 'margin_top_mm' | 'margin_bottom_mm' | 'margin_left_mm' | 'margin_right_mm';

const MARGIN_FIELDS: Array<{ label: string; side: MarginSide }> = [
  { label: '上边距(mm)', side: 'margin_top_mm' },
  { label: '下边距(mm)', side: 'margin_bottom_mm' },
  { label: '左边距(mm)', side: 'margin_left_mm' },
  { label: '右边距(mm)', side: 'margin_right_mm' },
];

/** 导出配置「页面」分段：纸型、分节/分册、边距、页眉页脚与页码。 */
export function ExportPageSegment({ options, blind, onPatchOptions }: SegmentProps) {
  const patchMarginSide = (side: MarginSide, value: number) => {
    onPatchOptions(patchMargins(options, { [side]: value }));
  };
  return (
    <>
      <div className={styles.fieldGrid}>
        <Form.Item label="纸型">
          <Select
            value={options.paper_size ?? 'a4'}
            options={[
              { value: 'a4', label: 'A4' },
              { value: 'letter', label: 'Letter' },
            ]}
            onChange={(paper_size) => onPatchOptions({ paper_size })}
          />
        </Form.Item>
        <Form.Item label="按章分节">
          <Switch
            checked={options.chapter_section_break !== false}
            disabled={blind || options.split_by_l1 === true}
            onChange={(chapter_section_break) => onPatchOptions({ chapter_section_break })}
          />
        </Form.Item>
        <Form.Item
          label="按一级章分册"
          extra="每个一级章单独一本 DOCX；默认附本册可见目录，关闭评分索引"
        >
          <Switch
            checked={options.split_by_l1 === true}
            onChange={(split_by_l1) =>
              onPatchOptions(
                split_by_l1
                  ? {
                      split_by_l1: true,
                      toc_mode: 'visible_outline',
                      include_static_toc: false,
                      include_score_index: false,
                      chapter_section_break: false,
                    }
                  : { split_by_l1: false },
              )
            }
          />
        </Form.Item>
        <Form.Item label="页眉距边(mm)">
          <InputNumber
            min={10}
            max={40}
            style={{ width: '100%' }}
            value={options.header_distance_mm ?? 20}
            onChange={(v) => onPatchOptions({ header_distance_mm: Number(v) || 20 })}
          />
        </Form.Item>
        <Form.Item label="页脚距边(mm)">
          <InputNumber
            min={10}
            max={40}
            style={{ width: '100%' }}
            value={options.footer_distance_mm ?? 20}
            onChange={(v) => onPatchOptions({ footer_distance_mm: Number(v) || 20 })}
          />
        </Form.Item>
        {MARGIN_FIELDS.map(({ label, side }) => (
          <Form.Item key={side} label={label}>
            <InputNumber
              min={10}
              max={40}
              style={{ width: '100%' }}
              value={options[side] ?? options.margin_mm ?? 25}
              onChange={(v) => patchMarginSide(side, Number(v) || 25)}
            />
          </Form.Item>
        ))}
      </div>
      <Form.Item label="页眉文案">
        <Input
          placeholder={blind ? '暗标模式已禁用页眉' : '可选；按章分节时优先用章标题'}
          disabled={blind}
          value={options.header_text ?? ''}
          onChange={(e) => onPatchOptions({ header_text: e.target.value || null })}
        />
      </Form.Item>
      <Form.Item
        label="正文背景图 ID"
        extra={blind ? '暗标模式会移除正文背景图' : '填写图片库中的图片 ID；仅覆盖正文页，不覆盖封面和目录。'}
      >
        <Input
          disabled={blind}
          value={options.header_background_key ?? ''}
          placeholder="可选"
          onChange={(e) => onPatchOptions({ header_background_key: e.target.value.trim() || null })}
        />
      </Form.Item>
      <div className={styles.fieldGrid}>
        <Form.Item label="页码">
          <Switch
            checked={options.page_numbers !== false}
            onChange={(page_numbers) => onPatchOptions({ page_numbers })}
          />
        </Form.Item>
        <Form.Item label="页码对齐">
          <Select
            disabled={options.page_numbers === false}
            value={options.page_number_align ?? 'center'}
            options={[
              { value: 'left', label: '左' },
              { value: 'center', label: '中' },
              { value: 'right', label: '右' },
            ]}
            onChange={(page_number_align) => onPatchOptions({ page_number_align })}
          />
        </Form.Item>
        <Form.Item label="页码格式">
          <Select
            disabled={options.page_numbers === false}
            value={options.page_number_format ?? 'numeric'}
            options={[
              { value: 'numeric', label: '1, 2, 3' },
              { value: 'cn_page', label: '第1页' },
            ]}
            onChange={(page_number_format) => onPatchOptions({ page_number_format })}
          />
        </Form.Item>
      </div>
    </>
  );
}
