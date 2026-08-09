import { Tag } from 'antd';
import { useEffect, useState } from 'react';
import {
  fetchProjectKnowledgePolicy,
  listKnowledge,
  type KnowledgeItemPublic,
  type ProjectKnowledgeMode,
} from '../../../api/client';

const MODE_LABEL: Record<ProjectKnowledgeMode, string> = {
  auto: '自动召回',
  selected: '指定资料',
  none: '不使用',
};

/** 规划步只读展示项目知识策略。 */
export function PlanKnowledgeReadonly({
  projectId,
  knowledgeIds,
}: {
  projectId?: string;
  knowledgeIds: string[];
}) {
  const [items, setItems] = useState<KnowledgeItemPublic[]>([]);
  const [mode, setMode] = useState<ProjectKnowledgeMode | null>(null);
  const [ids, setIds] = useState<string[]>(knowledgeIds);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const [all, policy] = await Promise.all([
          listKnowledge(),
          projectId ? fetchProjectKnowledgePolicy(projectId) : Promise.resolve(null),
        ]);
        if (cancelled) return;
        if (policy) {
          setMode(policy.mode);
          setIds(policy.knowledge_ids);
          const set = new Set(policy.knowledge_ids);
          setItems(all.filter((it) => set.has(it.id)));
        } else {
          setMode(knowledgeIds.length ? 'selected' : 'auto');
          setIds(knowledgeIds);
          const set = new Set(knowledgeIds);
          setItems(all.filter((it) => set.has(it.id)));
        }
      } catch {
        if (!cancelled) {
          setItems([]);
          setMode(null);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [projectId, knowledgeIds]);

  const modeLabel = mode ? MODE_LABEL[mode] : '加载中';

  if (mode === 'none') {
    return (
      <div style={{ fontSize: 12, color: 'var(--color-text-tertiary)' }}>
        策略：{modeLabel}
      </div>
    );
  }

  if (mode === 'auto' || (!mode && !ids.length)) {
    return (
      <div style={{ fontSize: 12, color: 'var(--color-text-tertiary)' }}>
        策略：{modeLabel || '自动召回'}；可在第①步或正文抽屉中配置
      </div>
    );
  }

  return (
    <div>
      <div style={{ fontSize: 12, color: 'var(--color-text-secondary)', marginBottom: 4 }}>
        策略：{modeLabel}
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
        {items.length === 0
          ? ids.map((id) => <Tag key={id}>{id.slice(0, 8)}…</Tag>)
          : items.map((it) => (
              <Tag key={it.id}>{it.scope === 'system' ? `${it.title}（内置）` : it.title}</Tag>
            ))}
      </div>
    </div>
  );
}
