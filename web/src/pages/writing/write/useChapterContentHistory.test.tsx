import { act, renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { ChapterPublic } from '../../../api/client';
import { useChapterContentHistory } from './useChapterContentHistory';

const ch = (id: string, md: string) => ({ id, content_md: md }) as ChapterPublic;

describe('useChapterContentHistory', () => {
  it('切章或服务端正文变化时重置正文与撤销栈', () => {
    const { result, rerender } = renderHook(({ c }) => useChapterContentHistory(c), {
      initialProps: { c: ch('a', '甲') as ChapterPublic | null },
    });
    expect(result.current.content).toBe('甲');

    act(() => result.current.applyContent('甲乙')); // 首次 apply 视为编辑器回填，不入栈
    act(() => result.current.applyContent('甲乙丙'));
    expect(result.current.canUndo).toBe(true);

    rerender({ c: ch('b', '另一章') });
    expect(result.current.content).toBe('另一章');
    expect(result.current.canUndo).toBe(false);
    expect(result.current.canRedo).toBe(false);

    rerender({ c: ch('b', '服务端新正文') });
    expect(result.current.content).toBe('服务端新正文');
  });

  it('无章节时保留当前草稿', () => {
    const { result, rerender } = renderHook(({ c }) => useChapterContentHistory(c), {
      initialProps: { c: ch('a', '甲') as ChapterPublic | null },
    });
    rerender({ c: null });
    expect(result.current.content).toBe('甲');
  });
});
