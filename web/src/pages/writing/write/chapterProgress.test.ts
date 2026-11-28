import { describe, expect, it } from 'vitest';
import type { ChapterPublic } from '../../../api/client';
import {
  chapterNeedsBodyHydrate,
  isAbortError,
  isChapterDone,
  mergeChapterBodies,
  mergeChapterProgress,
} from './chapterProgress';

const ch = (p: Partial<ChapterPublic>): ChapterPublic =>
  ({
    id: 'c1',
    outline_node_id: 'n1',
    status: 'pending',
    content_md: '',
    content_chars: 0,
    ...p,
  }) as ChapterPublic;

describe('isChapterDone', () => {
  it('draft/done 或有正文字数即视为已完成', () => {
    expect(isChapterDone(undefined)).toBe(false);
    expect(isChapterDone(ch({ status: 'draft' }))).toBe(true);
    expect(isChapterDone(ch({ content_chars: 5 }))).toBe(true);
    expect(isChapterDone(ch({}))).toBe(false);
  });
});

describe('mergeChapterProgress', () => {
  it('summary 无正文时保留本地已加载正文', () => {
    const prev = [ch({ content_md: '旧正文', content_chars: 3 })];
    const next = [ch({ status: 'generating', content_md: '', content_chars: 0 })];
    const merged = mergeChapterProgress(prev, next);
    expect(merged[0].content_md).toBe('旧正文');
    expect(merged[0].status).toBe('generating');
    expect(merged[0].content_chars).toBe(3);
  });
  it('服务端带正文时直接采用', () => {
    const next = [ch({ content_md: '新', content_chars: 1 })];
    expect(mergeChapterProgress([ch({ content_md: '旧' })], next)[0].content_md).toBe('新');
  });
});

describe('mergeChapterBodies', () => {
  it('全文无正文只同步状态，不覆盖本地正文', () => {
    const prev = [ch({ content_md: '本地', status: 'generating' })];
    const merged = mergeChapterBodies(prev, [ch({ status: 'done', content_md: '' })]);
    expect(merged[0].content_md).toBe('本地');
    expect(merged[0].status).toBe('done');
  });
});

describe('chapterNeedsBodyHydrate', () => {
  it('有字数但无正文需要补拉', () => {
    expect(chapterNeedsBodyHydrate(ch({ content_chars: 10 }))).toBe(true);
    expect(chapterNeedsBodyHydrate(ch({ content_chars: 10, content_md: 'x' }))).toBe(false);
    expect(chapterNeedsBodyHydrate(ch({}))).toBe(false);
  });
});

describe('isAbortError', () => {
  it('识别 AbortError 与 ABORTED', () => {
    expect(isAbortError(new DOMException('x', 'AbortError'))).toBe(true);
    expect(isAbortError(new Error('ABORTED'))).toBe(true);
    expect(isAbortError(new Error('other'))).toBe(false);
  });
});
