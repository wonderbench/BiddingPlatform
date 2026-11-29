import { App } from 'antd';
import { useEffect, useState } from 'react';
import { ApiError, fetchImageKeywords, type ChapterPublic } from '../../../api/client';
import {
  canAutoFetchImageKeywords,
  extractImageKeywords,
  getCachedImageKeywords,
  imageKeywordsCacheKey,
  markAutoFetchedImageKeywords,
  setCachedImageKeywords,
} from './editorMediaOps';
import type { EditorToolPanel } from './WriteEditorToolbar';

/** 插图面板关键词：打开面板时自动加载，可强制刷新；失败回退本地粗提。 */
export function useChapterImageKeywords(
  projectId: string,
  chapter: ChapterPublic | null,
  content: string,
  activePanel: EditorToolPanel,
) {
  const { message } = App.useApp();
  const [keywords, setKeywords] = useState<string[]>([]);
  const [kwLoading, setKwLoading] = useState(false);

  const chapterId = chapter?.id;
  const chapterMd = chapter?.content_md;
  useEffect(() => {
    if (chapterId === undefined) return;
    setKeywords([]);
  }, [chapterId, chapterMd]);

  const loadKeywords = async (force = false) => {
    if (!projectId || !chapter) return;
    const excerpt = content.slice(0, 3000);
    const cacheKey = imageKeywordsCacheKey(projectId, chapter.outline_node_id, excerpt);
    const cached = getCachedImageKeywords(cacheKey);
    if (!force && cached?.length) {
      setKeywords(cached);
      return;
    }
    // 自动打开节流：短时间内改用本地粗提，避免反复同步打 LLM
    if (!force && !canAutoFetchImageKeywords(chapter.id)) {
      setKeywords(extractImageKeywords(chapter.title, content));
      return;
    }

    setKwLoading(true);
    try {
      if (!force) markAutoFetchedImageKeywords(chapter.id);
      const res = await fetchImageKeywords(projectId, {
        outline_node_id: chapter.outline_node_id,
        content_excerpt: excerpt || undefined,
      });
      const list = res.keywords.filter(Boolean);
      const next = list.length ? list : extractImageKeywords(chapter.title, content);
      setKeywords(next);
      setCachedImageKeywords(cacheKey, next);
    } catch (e) {
      const fallback = extractImageKeywords(chapter.title, content);
      setKeywords(fallback);
      if (force) {
        message.warning(e instanceof ApiError ? e.message : '关键词生成失败，已用本地提取');
      }
    } finally {
      setKwLoading(false);
    }
  };

  useEffect(() => {
    if (activePanel !== 'images' || !chapter) return;
    void loadKeywords(false);
  }, [activePanel, chapter?.id]);

  return { keywords, kwLoading, loadKeywords };
}
