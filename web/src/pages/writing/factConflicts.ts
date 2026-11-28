import type { ProjectFactPublic } from '../../api/client';

/** 待裁决冲突：状态为 conflict 且存在候选值。 */
export function isResolvableConflict(f: ProjectFactPublic): boolean {
  return f.status === 'conflict' && (f.candidates?.length ?? 0) > 0;
}

export function countConflicts(facts: ProjectFactPublic[]): number {
  return facts.filter(isResolvableConflict).length;
}

/** 顶栏角标：有冲突优先显示冲突数，否则显示待确认数。 */
export function factsBadgeCount(facts: ProjectFactPublic[]): number {
  const conflicts = countConflicts(facts);
  if (conflicts > 0) return conflicts;
  return facts.filter((f) => f.status === 'extracted').length;
}

/** 补遗通常以最新为准，但只作提示，绝不自动采纳。 */
export function addendumHint(sourceKind: string): string | null {
  return sourceKind === 'addendum' ? '补遗通常以最新为准' : null;
}

/** 人工裁决的自定义值：去空白后不得为空。 */
export function normalizeCustomValue(raw: string): string | null {
  const v = raw.trim();
  return v ? v.slice(0, 2000) : null;
}
