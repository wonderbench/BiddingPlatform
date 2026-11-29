/** 图库元数据：标签规范化与检索参数构造（纯函数，与后端规则保持一致）。 */

export const MAX_TAGS_PER_IMAGE = 10;
export const MAX_TAG_LENGTH = 20;

export type ImageSortKey = 'recent' | 'name';

export interface ImageFilters {
  q: string;
  tag?: string;
  category?: string;
  unusedOnly: boolean;
  sort: ImageSortKey;
}

export const DEFAULT_FILTERS: ImageFilters = { q: '', unusedOnly: false, sort: 'recent' };

/** 合并空白、转小写、去空与去重，保持首次出现顺序。 */
export function normalizeTags(raw: string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const item of raw) {
    const tag = item.trim().split(/\s+/).join(' ').toLowerCase();
    if (tag && !seen.has(tag)) {
      seen.add(tag);
      out.push(tag);
    }
  }
  return out;
}

/** 返回首个不合法原因；合法返回 null。 */
export function tagsError(tags: string[]): string | null {
  if (tags.some((tag) => tag.length > MAX_TAG_LENGTH)) {
    return `单个标签最长 ${MAX_TAG_LENGTH} 个字符`;
  }
  if (tags.length > MAX_TAGS_PER_IMAGE) return `每张图片最多 ${MAX_TAGS_PER_IMAGE} 个标签`;
  return null;
}

export function buildImageQuery(
  galleryId: string,
  filters: ImageFilters,
  page: number,
  pageSize: number,
): Record<string, string> {
  const params: Record<string, string> = {
    gallery_id: galleryId,
    sort: filters.sort,
    limit: String(pageSize),
    offset: String((page - 1) * pageSize),
  };
  const q = filters.q.trim();
  if (q) params.q = q;
  if (filters.tag) params.tag = filters.tag;
  if (filters.category) params.category = filters.category;
  if (filters.unusedOnly) params.unused_only = 'true';
  return params;
}

export function hasActiveFilters(filters: ImageFilters): boolean {
  return Boolean(filters.q.trim() || filters.tag || filters.category || filters.unusedOnly);
}
