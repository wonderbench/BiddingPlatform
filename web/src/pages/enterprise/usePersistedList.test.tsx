import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { usePersistedList } from './usePersistedList';

type Row = { id: string };

describe('usePersistedList', () => {
  it('挂载时已有数据即直接可用，后续 source 变化会同步', () => {
    const persist = vi.fn(async () => {});
    const { result, rerender } = renderHook(
      ({ source }: { source: unknown[] | undefined }) => usePersistedList<Row>(source, persist),
      { initialProps: { source: [{ id: 'a' }] as unknown[] | undefined } },
    );
    expect(result.current[0]).toEqual([{ id: 'a' }]);
    rerender({ source: [{ id: 'b' }] });
    expect(result.current[0]).toEqual([{ id: 'b' }]);
  });

  it('数据延迟到达时补入列表，更新后串行落库', async () => {
    const persist = vi.fn(async () => {});
    const { result, rerender } = renderHook(
      ({ source }: { source: unknown[] | undefined }) => usePersistedList<Row>(source, persist),
      { initialProps: { source: undefined as unknown[] | undefined } },
    );
    expect(result.current[0]).toEqual([]);
    rerender({ source: [{ id: 'a' }] });
    expect(result.current[0]).toEqual([{ id: 'a' }]);
    await act(async () => {
      result.current[1]((prev) => [...prev, { id: 'c' }]);
    });
    expect(persist).toHaveBeenCalledWith([{ id: 'a' }, { id: 'c' }]);
  });
});
