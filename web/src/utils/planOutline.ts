export type PlanOutlineItem = {
  level: number;
  title: string;
};

/**
 * 从规划 Markdown 抽取标题作左栏目录（仅 ATX #～###）。
 */
export function extractPlanOutline(md: string): PlanOutlineItem[] {
  const items: PlanOutlineItem[] = [];
  for (const raw of (md || '').split('\n')) {
    const line = raw.trim();
    const m = /^(#{1,3})\s+(.+?)\s*$/.exec(line);
    if (!m) continue;
    const title = m[2].replace(/\s+#+\s*$/, '').trim();
    if (!title) continue;
    items.push({ level: m[1].length, title });
  }
  return items;
}

/** @deprecated 分章列表请用 resolveCatalogChapters；保留作兼容别名 */
export { extractPlanSectionChapters as extractPlanChapters } from './catalogChapters';
