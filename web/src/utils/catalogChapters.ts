/** 方案目录配置：分章标题来源（对齐小晓：评分项/目录依据，而非规划稿大标题）。 */

const NON_CHAPTER_SCORE_RE = /价格|报价|商务标/;
/** 人员/业绩等通常不进目录分章配置 */
const QUALIFICATION_SCORE_RE = /负责人|技术人员|车辆情况|类似项目|体系认证|业绩|资质/;

export function isCatalogChapterScoreName(name: string): boolean {
  const n = name.trim();
  if (!n) return false;
  if (NON_CHAPTER_SCORE_RE.test(n)) return false;
  if (QUALIFICATION_SCORE_RE.test(n)) return false;
  return true;
}

export function looksLikePlanDocTitle(title: string): boolean {
  const t = title.trim();
  if (!t) return true;
  return /规划方案|项目规划/.test(t) && t.length >= 16;
}

/**
 * 分章列表优先级：评分项（score）→ 目录依据行 → 规划稿二级标题（跳过文档大标题 H1）。
 */
export function resolveCatalogChapters(input: {
  basisMode?: string | null;
  scoreNames?: string[];
  catalogLines?: string[];
  planMd?: string;
}): string[] {
  const mode = (input.basisMode || '').trim() || (input.scoreNames?.length ? 'score' : '');
  if (mode === 'score') {
    const fromScores = (input.scoreNames || [])
      .map((n) => n.trim())
      .filter(isCatalogChapterScoreName);
    if (fromScores.length) return fromScores;
  }
  const lines = (input.catalogLines || []).map((l) => l.trim()).filter(Boolean);
  if (lines.length) return lines;

  return extractPlanSectionChapters(input.planMd || '');
}

/** 规划稿回退：优先 ##；仅有多个非文档标题的 # 时才用 H1。 */
export function extractPlanSectionChapters(md: string): string[] {
  const level1: string[] = [];
  const level2: string[] = [];
  for (const raw of (md || '').split('\n')) {
    const line = raw.trim();
    const m = /^(#{1,3})\s+(.+?)\s*$/.exec(line);
    if (!m) continue;
    const title = m[2].replace(/\s+#+\s*$/, '').trim();
    if (!title) continue;
    const depth = m[1].length;
    if (depth === 1) level1.push(title);
    else if (depth === 2) level2.push(title);
  }
  if (level2.length) return level2;
  return level1.filter((t) => !looksLikePlanDocTitle(t));
}
