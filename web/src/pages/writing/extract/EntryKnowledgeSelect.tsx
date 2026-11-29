import { App, Radio, Select } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  fetchProjectKnowledgePolicy,
  listKnowledge,
  putProjectKnowledgePolicy,
  type KnowledgeItemPublic,
  type ProjectKnowledgeMode,
  type ProjectKnowledgePolicy,
} from '../../../api/client';
import { buildKnowledgeSelectOptionGroups } from '../../knowledge/knowledgeLabels';

const MODE_OPTIONS: { value: ProjectKnowledgeMode; label: string }[] = [
  { value: 'auto', label: '自动召回' },
  { value: 'selected', label: '指定资料' },
  { value: 'none', label: '不使用' },
];

/** 写标第①步：项目默认知识策略。 */
export function EntryKnowledgeSelect({
  projectId,
  value,
  onChange,
  onBusyChange,
}: {
  projectId: string;
  value: string[];
  onChange: (ids: string[]) => void;
  onBusyChange?: (busy: boolean) => void;
}) {
  const { message } = App.useApp();
  const [options, setOptions] = useState<KnowledgeItemPublic[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [mode, setMode] = useState<ProjectKnowledgeMode>('auto');
  const [ids, setIds] = useState<string[]>(value);
  // 父级值或项目变化时在渲染期同步镜像状态，避免 effect 内同步 setState
  const [prevValue, setPrevValue] = useState(value);
  const [prevProjectId, setPrevProjectId] = useState(projectId);
  if (value !== prevValue) {
    setPrevValue(value);
    setIds(value);
  }
  if (projectId !== prevProjectId) {
    setPrevProjectId(projectId);
    setLoading(true);
  }

  const setBusy = useCallback(
    (busy: boolean) => {
      setSaving(busy);
      onBusyChange?.(busy);
    },
    [onBusyChange],
  );

  const load = useCallback(
    () =>
      Promise.all([
        listKnowledge(),
        projectId ? fetchProjectKnowledgePolicy(projectId) : Promise.resolve(null),
      ])
        .then(([items, policy]) => {
          setOptions(items.filter((it) => it.status === 'ready'));
          if (policy) {
            setMode(policy.mode);
            setIds(policy.knowledge_ids);
            onChange(policy.knowledge_ids);
          }
        })
        .catch((err) => {
          message.error(err instanceof ApiError ? err.message : '加载知识策略失败');
        })
        .finally(() => setLoading(false)),
    [message, onChange, projectId],
  );

  useEffect(() => {
    void load();
  }, [load]);

  const persist = async (next: ProjectKnowledgePolicy) => {
    if (!projectId) return;
    setBusy(true);
    try {
      const updated = await putProjectKnowledgePolicy(projectId, next);
      setMode(updated.mode);
      setIds(updated.knowledge_ids);
      onChange(updated.knowledge_ids);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '保存知识策略失败');
      setLoading(true);
      await load();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <div style={{ marginBottom: 6, color: 'var(--color-text-secondary)', fontSize: 13 }}>
        项目默认知识策略
      </div>
      <Radio.Group
        optionType="button"
        buttonStyle="solid"
        value={mode}
        disabled={loading || saving}
        options={MODE_OPTIONS}
        onChange={(e) => {
          const nextMode = e.target.value as ProjectKnowledgeMode;
          setMode(nextMode);
          if (nextMode === 'selected') {
            // 先切本地 UI，待用户选满至少一份后再持久化（空 selected 会被后端拒绝）
            return;
          }
          setIds([]);
          void persist({ mode: nextMode, knowledge_ids: [] });
        }}
        style={{ marginBottom: 8 }}
      />
      {mode === 'selected' ? (
        <Select
          mode="multiple"
          allowClear
          style={{ width: '100%' }}
          placeholder="选择写作时引用的资料（须至少一份）"
          value={ids}
          loading={loading || saving}
          options={buildKnowledgeSelectOptionGroups(options)}
          onChange={(nextIds: string[]) => {
            setIds(nextIds);
            onChange(nextIds);
            if (nextIds.length === 0) {
              message.warning('指定资料模式至少选择一份');
              return;
            }
            void persist({ mode: 'selected', knowledge_ids: nextIds });
          }}
          optionFilterProp="label"
          maxTagCount="responsive"
        />
      ) : (
        <div style={{ fontSize: 12, color: 'var(--color-text-tertiary)' }}>
          {mode === 'auto'
            ? '写作时在可见就绪资料中自动召回相关片段'
            : '项目默认不注入知识库资料'}
        </div>
      )}
    </div>
  );
}
