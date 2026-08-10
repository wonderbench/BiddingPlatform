import type { OutlineNodePublic } from '../api/client';
import type { ScoreItem } from './scoreItems';

/** 递归收集目录树上全部 score_refs 原始串。 */
export function walkOutlineScoreRefs(nodes: OutlineNodePublic[]): string[] {
  const out: string[] = [];
  const walk = (list: OutlineNodePublic[]) => {
    for (const n of list) {
      if (n.score_refs?.length) out.push(...n.score_refs);
      if (n.children?.length) walk(n.children);
    }
  };
  walk(nodes);
  return out;
}

/** 与后端 resolve_scores_by_refs 对齐：先 id，再名称，再序号。 */
export function resolveScoresByRefs(
  items: ScoreItem[],
  refs: string[] | null | undefined,
): ScoreItem[] {
  if (!refs?.length || !items.length) return [];
  const byId = new Map(items.map((x) => [x.id, x]));
  const byName = new Map(items.map((x) => [x.name, x]));
  const seen = new Set<string>();
  const out: ScoreItem[] = [];
  for (const ref of refs) {
    const key = String(ref).trim();
    if (!key) continue;
    let hit = byId.get(key) ?? byName.get(key);
    if (!hit && /^\d+$/.test(key)) {
      const i = Number(key) - 1;
      if (i >= 0 && i < items.length) hit = items[i];
    }
    if (!hit || seen.has(hit.id)) continue;
    seen.add(hit.id);
    out.push(hit);
  }
  return out;
}

export type ScoreCoverageStats = {
  total: number;
  mapped: number;
  unmappedItems: ScoreItem[];
};

/** 覆盖率：解析结果中有多少评分项被目录 refs 解析命中。 */
export function computeScoreCoverage(
  items: ScoreItem[],
  nodes: OutlineNodePublic[],
): ScoreCoverageStats {
  const allRefs = walkOutlineScoreRefs(nodes);
  const resolved = resolveScoresByRefs(items, allRefs);
  const mappedIds = new Set(resolved.map((r) => r.id));
  const unmappedItems = items.filter((it) => !mappedIds.has(it.id));
  return {
    total: items.length,
    mapped: mappedIds.size,
    unmappedItems,
  };
}

const TAG_NAME_MAX = 10;

export function shortScoreName(name: string): string {
  const t = name.trim();
  if (t.length <= TAG_NAME_MAX) return t;
  return `${t.slice(0, TAG_NAME_MAX)}…`;
}

export function nodeScoreTagSummary(
  items: ScoreItem[],
  refs: string[] | null | undefined,
  maxTags = 2,
): { tags: string[]; extra: number } {
  const resolved = resolveScoresByRefs(items, refs);
  const names = resolved.map((r) => shortScoreName(r.name));
  if (names.length <= maxTags) return { tags: names, extra: 0 };
  return { tags: names.slice(0, maxTags), extra: names.length - maxTags };
}

/** 技术评分映射偏低时的短提示；无偏低则返回 null。 */
export function schemeCoverageWarnText(
  schemeCoverage: number | null | undefined,
  unmappedIds: string[] | null | undefined,
  items: ScoreItem[],
  maxNames = 6,
): string | null {
  if (typeof schemeCoverage !== 'number' || schemeCoverage >= 0.7) return null;
  const pct = Math.round(schemeCoverage * 100);
  const byId = new Map(items.map((it) => [it.id, it.name]));
  const ids = (unmappedIds || []).filter(Boolean);
  const names = ids.map((id) => byId.get(id) || id).filter(Boolean);
  if (!names.length) return `技术评分映射约 ${pct}%，请人工核对未映射项`;
  const shown = names.slice(0, maxNames);
  const extra = names.length > maxNames ? `等 ${names.length} 项` : '';
  return `技术评分映射约 ${pct}%：未映射 ${shown.join('、')}${extra}`;
}
