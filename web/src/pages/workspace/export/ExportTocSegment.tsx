import { Form, Select, Switch } from 'antd';
import styles from '../ExportPage.module.css';
import type { SegmentProps } from './segmentTypes';

/** 导出配置「目录」分段。 */
export function ExportTocSegment({ options, onPatchOptions }: SegmentProps) {
  const tocMode = options.toc_mode ?? (options.include_static_toc === false ? 'none' : 'word_field');
  return (
    <>
      <Form.Item
        label="目录"
        extra={options.split_by_l1 === true ? '本册可见目录不含页码' : 'Word 目录需在交稿前更新域'}
      >
        <Select
          value={tocMode}
          options={[
            { value: 'none', label: '不生成目录' },
            { value: 'visible_outline', label: '可见目录（无页码）' },
            { value: 'word_field', label: 'Word 自动目录' },
          ]}
          onChange={(toc_mode) => onPatchOptions({ toc_mode, include_static_toc: toc_mode === 'word_field' })}
        />
      </Form.Item>
      <Form.Item label="评分响应索引">
        <Switch
          checked={options.include_score_index !== false}
          disabled={options.split_by_l1 === true}
          onChange={(include_score_index) => onPatchOptions({ include_score_index })}
        />
      </Form.Item>
      <div className={styles.fieldGrid}>
        <Form.Item label="显示级别">
          <Select
            disabled={tocMode === 'none'}
            value={options.toc_max_level ?? 3}
            options={[1, 2, 3].map((v) => ({ value: v, label: `到第 ${v} 级` }))}
            onChange={(toc_max_level) => onPatchOptions({ toc_max_level })}
          />
        </Form.Item>
        <Form.Item label="前导符">
          <Select
            disabled={tocMode === 'none'}
            value={options.toc_leader ?? 'dots'}
            options={[
              { value: 'dots', label: '……' },
              { value: 'none', label: '无' },
              { value: 'dash', label: '----' },
            ]}
            onChange={(toc_leader) => onPatchOptions({ toc_leader })}
          />
        </Form.Item>
      </div>
    </>
  );
}
