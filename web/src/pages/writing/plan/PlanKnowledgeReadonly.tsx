import { Tag } from 'antd';
import { useEffect, useState } from 'react';
import { listKnowledge, type KnowledgeItemPublic } from '../../../api/client';

/** 规划步只读展示项目已选知识库。 */
export function PlanKnowledgeReadonly({ knowledgeIds }: { knowledgeIds: string[] }) {
  const [items, setItems] = useState<KnowledgeItemPublic[]>([]);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const all = await listKnowledge();
        if (cancelled) return;
        const set = new Set(knowledgeIds);
        setItems(all.filter((it) => set.has(it.id)));
      } catch {
        if (!cancelled) setItems([]);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [knowledgeIds]);

  if (!knowledgeIds.length) {
    return (
      <div style={{ fontSize: 12, color: 'var(--color-text-tertiary)' }}>
        未选择知识库；可在第①步或正文抽屉中配置
      </div>
    );
  }

  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
      {items.length === 0
        ? knowledgeIds.map((id) => (
            <Tag key={id}>{id.slice(0, 8)}…</Tag>
          ))
        : items.map((it) => (
            <Tag key={it.id}>{it.scope === 'system' ? `${it.title}（内置）` : it.title}</Tag>
          ))}
    </div>
  );
}
