import type { KnowledgeItemPublic } from '../../api/client';

/** 左栏空间筛选（含「全部」） */
export type KnowledgeScopeFilter = 'all' | 'system' | 'user';

export const SCOPE_FILTER_LABELS: Record<KnowledgeScopeFilter, string> = {
  all: '全部',
  system: '内置规范',
  user: '我的资料',
};

export const KNOWLEDGE_CATEGORY_KEYS = [
  'construction',
  'maintenance',
  'design',
  'testing',
  'management',
  'other',
  'uncategorized',
] as const;

export type KnowledgeCategoryKey = (typeof KNOWLEDGE_CATEGORY_KEYS)[number];

export const CATEGORY_LABELS: Record<KnowledgeCategoryKey, string> = {
  construction: '施工',
  maintenance: '养护',
  design: '设计',
  testing: '检测试验',
  management: '管理办法',
  other: '其他',
  uncategorized: '未分类',
};

export function categoryLabel(category: string | null | undefined): string {
  if (!category) return CATEGORY_LABELS.uncategorized;
  return CATEGORY_LABELS[category as KnowledgeCategoryKey] ?? category;
}

/** 撰写多选：类目前缀 + 标题 */
export function knowledgeSelectLabel(item: KnowledgeItemPublic): string {
  const prefix =
    item.category && item.category !== 'uncategorized'
      ? `${categoryLabel(item.category)} · `
      : '';
  return `${prefix}${item.title}`;
}

type SelectOption = { value: string; label: string };
export type SelectOptionGroup = { label: string; options: SelectOption[] };

/** 按内置 / 我的分组，供写标 Select 使用 */
export function buildKnowledgeSelectOptionGroups(
  items: KnowledgeItemPublic[],
): SelectOptionGroup[] {
  const system: SelectOption[] = [];
  const user: SelectOption[] = [];
  for (const it of items) {
    const opt = { value: it.id, label: knowledgeSelectLabel(it) };
    if (it.scope === 'system') system.push(opt);
    else user.push(opt);
  }
  const groups: SelectOptionGroup[] = [];
  if (system.length) groups.push({ label: '内置规范', options: system });
  if (user.length) groups.push({ label: '我的资料', options: user });
  return groups;
}

/** 上传可选类目（不含 uncategorized） */
export const UPLOAD_CATEGORY_OPTIONS = KNOWLEDGE_CATEGORY_KEYS.filter(
  (k) => k !== 'uncategorized',
).map((key) => ({
  value: key,
  label: CATEGORY_LABELS[key],
}));
