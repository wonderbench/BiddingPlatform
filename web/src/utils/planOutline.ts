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

/**
 * 分章列表：优先一级标题，否则二级（与后端 extract_plan_chapter_titles 对齐）。
 */
export function extractPlanChapters(md: string): string[] {
  const outline = extractPlanOutline(md);
  const level1 = outline.filter((i) => i.level === 1).map((i) => i.title);
  if (level1.length) return level1;
  return outline.filter((i) => i.level === 2).map((i) => i.title);
}
