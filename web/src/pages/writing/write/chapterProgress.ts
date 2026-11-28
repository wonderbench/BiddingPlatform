import type { ChapterPublic } from '../../../api/client';
import { countContentChars } from '../../../utils/outlineTreeOps';

export function isChapterDone(c: ChapterPublic | undefined): boolean {
  if (!c) return false;
  if (c.status === 'done' || c.status === 'draft') return true;
  return chapterCharCount(c) > 0;
}

export function chapterCharCount(c: ChapterPublic | undefined): number {
  if (!c) return 0;
  if (typeof c.content_chars === 'number' && c.content_chars > 0) return c.content_chars;
  return countContentChars(c.content_md);
}

/** summary 轮询合并：保留本地已加载正文，用服务端 status/字数刷新进度。 */
export function mergeChapterProgress(
  prev: ChapterPublic[],
  next: ChapterPublic[],
): ChapterPublic[] {
  const prevById = new Map(prev.map((c) => [c.id, c]));
  return next.map((n) => {
    const old = prevById.get(n.id);
    if (!old) return n;
    const nextHasBody = Boolean((n.content_md || '').trim());
    if (nextHasBody) return n;
    return {
      ...n,
      content_md: old.content_md,
      knowledge_hits: n.knowledge_hits?.length ? n.knowledge_hits : old.knowledge_hits,
      content_chars: n.content_chars || old.content_chars || countContentChars(old.content_md),
    };
  });
}

/** 将全文列表中的正文合并进当前章节状态（补 summary 缺口）。 */
export function mergeChapterBodies(
  prev: ChapterPublic[],
  full: ChapterPublic[],
): ChapterPublic[] {
  const fullById = new Map(full.map((c) => [c.id, c]));
  return prev.map((c) => {
    const f = fullById.get(c.id);
    if (!f) return c;
    const body = (f.content_md || '').trim();
    if (!body) return { ...c, status: f.status, content_chars: f.content_chars || c.content_chars };
    return {
      ...c,
      content_md: f.content_md,
      status: f.status,
      content_chars: f.content_chars || countContentChars(f.content_md),
      knowledge_hits: f.knowledge_hits?.length ? f.knowledge_hits : c.knowledge_hits,
      version: f.version,
      model_used: f.model_used,
      updated_at: f.updated_at,
    };
  });
}

export function chapterNeedsBodyHydrate(c: ChapterPublic): boolean {
  const chars =
    typeof c.content_chars === 'number' && c.content_chars > 0
      ? c.content_chars
      : 0;
  if (chars <= 0 && c.status !== 'draft' && c.status !== 'done') return false;
  return !(c.content_md || '').trim() && (chars > 0 || c.status === 'draft' || c.status === 'done');
}

export function isAbortError(e: unknown): boolean {
  return (
    (e instanceof DOMException && e.name === 'AbortError') ||
    (e instanceof Error && (e.name === 'AbortError' || e.message === 'ABORTED'))
  );
}
