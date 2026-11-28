import type { ProposalLeafMappingPublic } from '../../../api/generated/models';
import type { ProposalMappingItem, ProposalPreview } from '../../../api/client';

export type ProposalRow = {
  leaf: ProposalLeafMappingPublic;
  /** 用户确认的来源章节；null 表示该叶子不导入 */
  sectionIndex: number | null;
  onConflict: 'overwrite' | 'keep';
};

/** 预览结果转为可编辑行：冲突默认保留原文，保证不会无声覆盖。 */
export function buildProposalRows(preview: ProposalPreview): ProposalRow[] {
  return (preview.leaves ?? []).map((leaf) => ({
    leaf,
    sectionIndex: leaf.section_index ?? null,
    onConflict: 'keep',
  }));
}

/** 叶子已有内容且选了来源章节时，需要用户给出覆盖/保留选择。 */
export function needsConflictChoice(row: ProposalRow): boolean {
  return row.sectionIndex !== null && (row.leaf.existing_chars ?? 0) > 0;
}

/** 同一来源章节被多个叶子选中的下标集合（提交前拦截）。 */
export function duplicateSectionIndexes(rows: ProposalRow[]): Set<number> {
  const seen = new Set<number>();
  const dup = new Set<number>();
  for (const row of rows) {
    if (row.sectionIndex === null) continue;
    if (seen.has(row.sectionIndex)) dup.add(row.sectionIndex);
    seen.add(row.sectionIndex);
  }
  return dup;
}

export function buildApplyItems(rows: ProposalRow[]): ProposalMappingItem[] {
  return rows
    .filter((row) => row.sectionIndex !== null)
    .map((row) => ({
      outline_node_id: row.leaf.outline_node_id,
      section_index: row.sectionIndex as number,
      expected_version: row.leaf.chapter_version,
      on_conflict: needsConflictChoice(row) ? row.onConflict : 'keep',
    }));
}

export function confidenceText(confidence: number | null | undefined): string {
  if (confidence === null || confidence === undefined) return '—';
  return `${Math.round(confidence * 100)}%`;
}
