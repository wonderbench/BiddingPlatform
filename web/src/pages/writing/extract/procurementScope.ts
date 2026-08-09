/** 采购需求/服务内容清单（非计价 BOQ）。 */
export type RequirementItemView = {
  category: string;
  title: string;
  detail?: string;
};

const CATEGORY_LABEL: Record<string, string> = {
  scope: '服务对象',
  task: '工作任务',
  work_task: '工作任务',
  deliverable: '成果物',
  standard: '标准规范',
  acceptance: '验收要求',
  scope_object: '服务对象',
  resource: '资源',
  commercial: '商务',
};

export function parseProcurementScope(raw: unknown): {
  summary: string | null;
  items: RequirementItemView[];
} {
  if (!raw || typeof raw !== 'object') {
    return { summary: null, items: [] };
  }
  const row = raw as Record<string, unknown>;
  const summary =
    typeof row.summary === 'string' && row.summary.trim() ? row.summary.trim() : null;
  const itemsRaw = Array.isArray(row.items) ? row.items : [];
  const items: RequirementItemView[] = [];
  for (const it of itemsRaw) {
    if (!it || typeof it !== 'object') continue;
    const r = it as Record<string, unknown>;
    const title = String(r.title || '').trim();
    if (!title) continue;
    const category = String(r.category || r.kind || 'task').trim() || 'task';
    items.push({
      category,
      title,
      detail: typeof r.detail === 'string' ? r.detail.trim() : undefined,
    });
  }
  return { summary, items };
}

export function categoryLabel(category: string): string {
  return CATEGORY_LABEL[category] || category;
}
