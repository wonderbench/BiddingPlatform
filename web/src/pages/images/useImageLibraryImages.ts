import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, queryGalleryImages } from '../../api/client';
import { mapImage, type GalleryImage } from './imageLibraryMappers';
import {
  DEFAULT_FILTERS,
  buildImageQuery,
  type ImageFilters,
} from './imageLibraryQuery';

/** 当前图库的服务端检索：筛选、排序、分页；过滤条件变化自动回到第 1 页。 */
export function useImageLibraryImages(galleryId: string | null) {
  const [filters, setFiltersState] = useState<ImageFilters>(DEFAULT_FILTERS);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [items, setItems] = useState<GalleryImage[]>([]);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  // 最近一次完成（成功或失败）的请求键；与当前请求键不等即视为加载中
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const seq = useRef(0);

  const requestKey = galleryId ? `${galleryId}|${JSON.stringify(filters)}|${page}|${pageSize}|${version}` : null;
  const loading = requestKey !== null && settledKey !== requestKey;

  // 无图库时在渲染期清空上次结果
  if (!galleryId && (items.length > 0 || total > 0 || error !== null)) {
    setItems([]);
    setTotal(0);
    setError(null);
  }

  useEffect(() => {
    if (!galleryId || !requestKey) return;
    const current = ++seq.current;
    void queryGalleryImages(buildImageQuery(galleryId, filters, page, pageSize))
      .then((res) => {
        if (current !== seq.current) return;
        setItems(res.items.map(mapImage));
        setTotal(res.total);
        setError(null);
      })
      .catch((err: unknown) => {
        if (current !== seq.current) return;
        setItems([]);
        setTotal(0);
        setError(err instanceof ApiError ? err.message : '加载图片失败');
      })
      .finally(() => {
        if (current === seq.current) setSettledKey(requestKey);
      });
  }, [galleryId, filters, page, pageSize, version, requestKey]);

  const setFilters = useCallback((patch: Partial<ImageFilters>) => {
    setFiltersState((prev) => ({ ...prev, ...patch }));
    setPage(1);
  }, []);

  const reset = useCallback(() => {
    setFiltersState(DEFAULT_FILTERS);
    setPage(1);
  }, []);

  const reload = useCallback(() => setVersion((v) => v + 1), []);

  const changePage = useCallback((nextPage: number, nextSize: number) => {
    setPage(nextPage);
    setPageSize(nextSize);
  }, []);

  return { filters, setFilters, reset, page, pageSize, changePage, items, total, loading, error: loading ? null : error, reload };
}
