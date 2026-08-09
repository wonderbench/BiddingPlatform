import { App, Select } from 'antd';
import type { ProjectKnowledgeMode } from '../../../api/client';
import { ApiError, putProjectKnowledgePolicy } from '../../../api/client';
import { buildKnowledgeSelectOptionGroups } from '../../knowledge/knowledgeLabels';
import type { KnowledgeItemPublic } from '../../../api/client';
import styles from './WritePage.module.css';

/** 写标抽屉内：项目默认知识策略（抽出以控制 WriteChapterDrawer 体量）。 */
export function WriteProjectKnowledgeField({
  projectId,
  kbMode,
  knowledgeIds,
  knowledgeOptions,
  savingKb,
  disabled,
  onModeChange,
  onIdsChange,
  onSavingChange,
  onBusyChange,
  onSaveFailedChange,
}: {
  projectId: string;
  kbMode: ProjectKnowledgeMode;
  knowledgeIds: string[];
  knowledgeOptions: KnowledgeItemPublic[];
  savingKb: boolean;
  disabled?: boolean;
  onModeChange: (mode: ProjectKnowledgeMode) => void;
  onIdsChange: (ids: string[]) => void;
  onSavingChange: (saving: boolean) => void;
  onBusyChange?: (busy: boolean) => void;
  onSaveFailedChange?: (failed: boolean) => void;
}) {
  const { message } = App.useApp();
  const knowledgeSelectOptions = buildKnowledgeSelectOptionGroups(knowledgeOptions);

  const persist = async (mode: ProjectKnowledgeMode, ids: string[]) => {
    onSavingChange(true);
    onBusyChange?.(true);
    onSaveFailedChange?.(false);
    try {
      const updated = await putProjectKnowledgePolicy(projectId, {
        mode,
        knowledge_ids: ids,
      });
      onModeChange(updated.mode);
      onIdsChange(updated.knowledge_ids);
      onSaveFailedChange?.(false);
    } catch (err) {
      onSaveFailedChange?.(true);
      message.error(err instanceof ApiError ? err.message : '保存知识策略失败');
    } finally {
      onSavingChange(false);
      onBusyChange?.(false);
    }
  };

  return (
    <div className={styles.editorField}>
      <div className={styles.editorFieldLabel}>项目知识策略</div>
      <Select
        size="small"
        className={styles.editorSelect}
        value={kbMode}
        loading={savingKb}
        disabled={disabled || savingKb}
        options={[
          { value: 'auto', label: '自动召回' },
          { value: 'selected', label: '指定资料' },
          { value: 'none', label: '不使用' },
        ]}
        onChange={(nextMode: ProjectKnowledgeMode) => {
          onModeChange(nextMode);
          if (nextMode === 'selected') {
            // 仅切本地 UI；选满资料后再持久化
            return;
          }
          onIdsChange([]);
          void persist(nextMode, []);
        }}
      />
      {kbMode === 'selected' ? (
        <Select
          mode="multiple"
          allowClear
          size="small"
          className={styles.editorSelect}
          style={{ marginTop: 8 }}
          placeholder="选择写作时引用的资料"
          value={knowledgeIds}
          loading={savingKb}
          disabled={disabled || savingKb}
          options={knowledgeSelectOptions}
          onChange={(ids: string[]) => {
            onIdsChange(ids);
            if (ids.length === 0) {
              message.warning('指定资料模式至少选择一份');
              return;
            }
            void persist('selected', ids);
          }}
          optionFilterProp="label"
          maxTagCount="responsive"
        />
      ) : null}
    </div>
  );
}
