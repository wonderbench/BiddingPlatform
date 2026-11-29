import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const acquire = vi.fn();
const release = vi.fn();
vi.mock('../../../api/client', () => ({
  acquireChapterEditLease: (...a: unknown[]) => acquire(...a),
  releaseChapterEditLease: (...a: unknown[]) => release(...a),
}));

import { ChapterLeaseAlert } from './ChapterLeaseAlert';
import { LEASE_HEARTBEAT_MS } from './chapterLease';
import { useChapterEditLease } from './useChapterEditLease';

function Probe({ open }: { open: boolean }) {
  const other = useChapterEditLease(open, 'p1', 'c1');
  return <ChapterLeaseAlert editor={other} />;
}

const flush = () => act(async () => { await Promise.resolve(); });

describe('useChapterEditLease', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    acquire.mockReset();
    release.mockReset().mockResolvedValue({});
  });
  afterEach(() => vi.useRealTimers());

  it('他人持有时显示提示，心跳续约，关闭时释放', async () => {
    acquire.mockResolvedValue({
      held_by_me: false,
      held_by_other: { user_id: 'u2', username: '李四', since: new Date().toISOString() },
    });
    const { rerender } = render(<Probe open />);
    await flush();
    expect(screen.getByText(/李四 正在编辑本章/)).toBeTruthy();
    expect(acquire).toHaveBeenCalledTimes(1);

    await act(async () => {
      vi.advanceTimersByTime(LEASE_HEARTBEAT_MS);
    });
    expect(acquire).toHaveBeenCalledTimes(2);

    rerender(<Probe open={false} />);
    expect(release).toHaveBeenCalledWith('p1', 'c1', { keepalive: true });
    expect(screen.queryByText(/正在编辑本章/)).toBeNull();
  });

  it('无人持有时不提示；获取失败不影响编辑', async () => {
    acquire.mockResolvedValueOnce({ held_by_me: true, held_by_other: null });
    render(<Probe open />);
    await flush();
    expect(screen.queryByText(/正在编辑本章/)).toBeNull();

    acquire.mockRejectedValue(new Error('boom'));
    await act(async () => {
      vi.advanceTimersByTime(LEASE_HEARTBEAT_MS);
    });
    expect(screen.queryByText(/正在编辑本章/)).toBeNull();
  });
});
