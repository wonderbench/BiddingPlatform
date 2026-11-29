import { useEffect, useState } from 'react';
import {
  acquireChapterEditLease,
  releaseChapterEditLease,
  type ChapterEditingBy,
} from '../../../api/client';
import { LEASE_HEARTBEAT_MS } from './chapterLease';

/**
 * 编辑器打开期间持有章节软租约并心跳；返回他人正在编辑的信息（仅提示，不阻断编辑）。
 * 关闭/切章/卸载时释放；页面关闭时用 keepalive 请求尽力释放。
 */
export function useChapterEditLease(
  open: boolean,
  projectId: string,
  chapterId: string | undefined,
): ChapterEditingBy | null {
  const [other, setOther] = useState<ChapterEditingBy | null>(null);
  const active = open && !!projectId && !!chapterId;
  // 未持有租约时在渲染期清掉旧提示（避免在 effect 内同步 setState）
  if (!active && other !== null) setOther(null);

  useEffect(() => {
    if (!open || !projectId || !chapterId) return;
    let cancelled = false;
    const beat = () => {
      acquireChapterEditLease(projectId, chapterId)
        .then((lease) => {
          if (!cancelled) setOther(lease.held_by_other ?? null);
        })
        .catch(() => {
          /* 租约只是提示，失败不影响编辑 */
        });
    };
    beat();
    const timer = window.setInterval(beat, LEASE_HEARTBEAT_MS);
    const onUnload = () => {
      releaseChapterEditLease(projectId, chapterId, { keepalive: true }).catch(() => undefined);
    };
    window.addEventListener('pagehide', onUnload);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      window.removeEventListener('pagehide', onUnload);
      releaseChapterEditLease(projectId, chapterId, { keepalive: true }).catch(() => undefined);
    };
  }, [open, projectId, chapterId]);

  return other;
}
