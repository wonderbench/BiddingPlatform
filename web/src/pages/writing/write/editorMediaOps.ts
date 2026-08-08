/** 从标题/正文粗提插图关键词（前端启发式，非 LLM） */
export function extractImageKeywords(title: string, content: string, limit = 16): string[] {
  const seeds: string[] = [];
  const push = (raw: string) => {
    const t = raw.replace(/[#>*_`|\[\](){}！？。，、；：""'']/g, ' ').trim();
    if (t.length >= 2 && t.length <= 16) seeds.push(t);
  };
  push(title);
  for (const part of title.split(/[、，,/／\s]+/)) push(part);
  for (const line of content.split('\n')) {
    const h = line.match(/^#{1,3}\s+(.+)$/);
    if (h) push(h[1]);
  }
  // 正文里再补短中文词，避免空列表
  if (seeds.length < 4) {
    const text = content
      .replace(/```[\s\S]*?```/g, ' ')
      .replace(/!\[[^\]]*]\([^)]*\)/g, ' ')
      .replace(/[#>*_`|\[\](){}]/g, ' ');
    for (const w of text.match(/[\u4e00-\u9fff]{2,8}/g) ?? []) push(w);
  }
  const seen = new Set<string>();
  const out: string[] = [];
  for (const w of seeds) {
    if (seen.has(w)) continue;
    seen.add(w);
    out.push(w);
    if (out.length >= limit) break;
  }
  return out;
}

/** 插图关键词会话缓存：降低面板反复打开时的同步 LLM 调用 */
const IMAGE_KW_CACHE_TTL_MS = 10 * 60 * 1000;
const IMAGE_KW_AUTO_THROTTLE_MS = 45_000;

type ImageKwCacheEntry = { keywords: string[]; fetchedAt: number };

const imageKwCache = new Map<string, ImageKwCacheEntry>();
const imageKwLastAutoAt = new Map<string, number>();

function fingerprintExcerpt(excerpt: string): string {
  const text = excerpt.slice(0, 3000);
  let hash = 2166136261;
  for (let i = 0; i < text.length; i += 1) {
    hash ^= text.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return `${text.length}:${hash >>> 0}`;
}

export function imageKeywordsCacheKey(
  projectId: string,
  outlineNodeId: string,
  contentExcerpt: string,
): string {
  return `${projectId}|${outlineNodeId}|${fingerprintExcerpt(contentExcerpt)}`;
}

export function getCachedImageKeywords(cacheKey: string): string[] | null {
  const hit = imageKwCache.get(cacheKey);
  if (!hit) return null;
  if (Date.now() - hit.fetchedAt > IMAGE_KW_CACHE_TTL_MS) {
    imageKwCache.delete(cacheKey);
    return null;
  }
  return hit.keywords;
}

export function setCachedImageKeywords(cacheKey: string, keywords: string[]): void {
  imageKwCache.set(cacheKey, { keywords: [...keywords], fetchedAt: Date.now() });
}

/** 自动打开面板时的节流：同章节短时间内不重复打 LLM（强制刷新不受限） */
export function canAutoFetchImageKeywords(chapterId: string): boolean {
  const last = imageKwLastAutoAt.get(chapterId) ?? 0;
  return Date.now() - last >= IMAGE_KW_AUTO_THROTTLE_MS;
}

export function markAutoFetchedImageKeywords(chapterId: string): void {
  imageKwLastAutoAt.set(chapterId, Date.now());
}

/** 清除 Markdown 图片与表格块 */
export function stripMarkdownMedia(md: string): string {
  const noImgs = md.replace(/!\[[^\]]*]\([^)]*\)\s*/g, '');
  const lines = noImgs.split('\n');
  const out: string[] = [];
  let inTable = false;
  for (const line of lines) {
    const trimmed = line.trim();
    const isTableRow = /^\|.*\|$/.test(trimmed) || /^\|?[\s:-]+\|[\s|:-]+$/.test(trimmed);
    if (isTableRow) {
      inTable = true;
      continue;
    }
    if (inTable && trimmed === '') {
      inTable = false;
      continue;
    }
    inTable = false;
    out.push(line);
  }
  return out.join('\n').replace(/\n{3,}/g, '\n\n').trim();
}

export function markdownTableTemplate(rows = 2, cols = 3): string {
  const safeCols = Math.min(8, Math.max(2, Math.floor(cols)));
  const safeRows = Math.min(20, Math.max(1, Math.floor(rows)));
  const header = `| ${Array.from({ length: safeCols }, (_, i) => `列${i + 1}`).join(' | ')} |`;
  const sep = `| ${Array.from({ length: safeCols }, () => '---').join(' | ')} |`;
  const body = Array.from({ length: safeRows }, () =>
    `| ${Array.from({ length: safeCols }, () => ' ').join(' | ')} |`,
  );
  return ['', header, sep, ...body, ''].join('\n');
}
