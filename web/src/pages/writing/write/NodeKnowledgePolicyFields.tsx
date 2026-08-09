import { Select } from 'antd';
import type { OutlineNodeKnowledgeMode } from '../../../api/client';
import type { SelectOptionGroup } from '../../knowledge/knowledgeLabels';
import styles from './WriteParagraphSettingsModal.module.css';

/** 节点知识策略字段（抽出以控制设置弹窗体量）。 */
export function NodeKnowledgePolicyFields({
  knowledgeMode,
  knowledgeIds,
  options,
  onModeChange,
  onIdsChange,
}: {
  knowledgeMode: OutlineNodeKnowledgeMode;
  knowledgeIds: string[];
  options: SelectOptionGroup[];
  onModeChange: (mode: OutlineNodeKnowledgeMode) => void;
  onIdsChange: (ids: string[]) => void;
}) {
  return (
    <>
      <div className={styles.field}>
        <span className={styles.label}>知识策略</span>
        <Select
          value={knowledgeMode}
          options={[
            { value: 'inherit', label: '继承项目' },
            { value: 'selected', label: '指定资料' },
            { value: 'none', label: '本章禁用' },
          ]}
          onChange={(m: OutlineNodeKnowledgeMode) => {
            onModeChange(m);
            if (m !== 'selected') onIdsChange([]);
          }}
          style={{ width: 160 }}
        />
      </div>
      {knowledgeMode === 'selected' ? (
        <div className={styles.field}>
          <span className={styles.label}>选择知识库</span>
          <Select
            mode="multiple"
            allowClear
            placeholder="从知识库中选择"
            value={knowledgeIds}
            options={options}
            onChange={onIdsChange}
            optionFilterProp="label"
          />
        </div>
      ) : null}
    </>
  );
}
