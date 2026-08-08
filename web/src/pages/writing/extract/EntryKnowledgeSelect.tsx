import { App, Select } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  listKnowledge,
  updateProject,
  type KnowledgeItemPublic,
} from '../../../api/client';
import { buildKnowledgeSelectOptionGroups } from '../../knowledge/knowledgeLabels';

/** 写标第①步：项目级知识库多选（仅 ready）。 */
export function EntryKnowledgeSelect({
  projectId,
  value,
  onChange,
}: {
  projectId: string;
  value: string[];
  onChange: (ids: string[]) => void;
}) {
  const { message } = App.useApp();
  const [options, setOptions] = useState<KnowledgeItemPublic[]>([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const items = await listKnowledge();
      setOptions(items.filter((it) => it.status === 'ready'));
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '加载知识库失败');
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div>
      <div style={{ marginBottom: 6, color: 'var(--color-text-secondary)', fontSize: 13 }}>
        引用知识库（可选）
      </div>
      <Select
        mode="multiple"
        allowClear
        style={{ width: '100%' }}
        placeholder="写作时优先引用的资料（内置规范可选）"
        value={value}
        loading={loading || saving}
        options={buildKnowledgeSelectOptionGroups(options)}
        onChange={(ids: string[]) => {
          onChange(ids);
          if (!projectId) return;
          void (async () => {
            setSaving(true);
            try {
              const updated = await updateProject(projectId, { knowledge_ids: ids });
              onChange(updated.knowledge_ids ?? ids);
            } catch (err) {
              message.error(err instanceof ApiError ? err.message : '保存知识库引用失败');
            } finally {
              setSaving(false);
            }
          })();
        }}
        optionFilterProp="label"
        maxTagCount="responsive"
      />
    </div>
  );
}
