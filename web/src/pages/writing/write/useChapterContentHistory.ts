import { useEffect, useRef, useState } from 'react';
import type { ChapterPublic } from '../../../api/client';

const HISTORY_CAP = 50;

/** 章节正文草稿与撤销/重做栈；章节或服务端正文变化时整体重置。 */
export function useChapterContentHistory(chapter: ChapterPublic | null) {
  const [content, setContent] = useState('');
  const [history, setHistory] = useState<string[]>([]);
  const [future, setFuture] = useState<string[]>([]);
  const applyingHistoryRef = useRef(false);

  const chapterId = chapter?.id;
  const chapterMd = chapter?.content_md;
  // 章节或服务端正文变化时在渲染期整体重置（避免在 effect 内同步 setState）
  const [seen, setSeen] = useState<{ id?: string; md?: string }>({});
  if (seen.id !== chapterId || seen.md !== chapterMd) {
    setSeen({ id: chapterId, md: chapterMd });
    if (chapterId !== undefined) {
      setContent(chapterMd ?? '');
      setHistory([]);
      setFuture([]);
    }
  }
  useEffect(() => {
    // 重置后的首次 applyContent（编辑器回填）不入撤销栈
    if (chapterId !== undefined) applyingHistoryRef.current = true;
  }, [chapterId, chapterMd]);

  const applyContent = (next: string, opts?: { recordHistory?: boolean }) => {
    const record = opts?.recordHistory !== false;
    if (record && !applyingHistoryRef.current && next !== content) {
      setHistory((h) => [...h.slice(-(HISTORY_CAP - 1)), content]);
      setFuture([]);
    }
    applyingHistoryRef.current = false;
    setContent(next);
  };

  const undo = () => {
    if (!history.length) return;
    const prev = history[history.length - 1];
    setFuture((f) => [content, ...f].slice(0, HISTORY_CAP));
    setHistory((h) => h.slice(0, -1));
    applyingHistoryRef.current = true;
    setContent(prev);
  };

  const redo = () => {
    if (!future.length) return;
    const [next, ...rest] = future;
    setHistory((h) => [...h.slice(-(HISTORY_CAP - 1)), content]);
    setFuture(rest);
    applyingHistoryRef.current = true;
    setContent(next);
  };

  return {
    content,
    applyContent,
    undo,
    redo,
    canUndo: history.length > 0,
    canRedo: future.length > 0,
  };
}
