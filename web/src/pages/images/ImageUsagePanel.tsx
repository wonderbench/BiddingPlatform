import { Alert, Empty, Spin } from 'antd';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ApiError, listImageUsage, type ImageReferencePublic } from '../../api/client';
import styles from './ImageLibraryMeta.module.css';

/** 图片使用位置：仅含当前用户可访问的项目。 */
export function ImageUsagePanel({ imageId }: { imageId: string }) {
  const [items, setItems] = useState<ImageReferencePublic[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // 切换图片时在渲染期回到加载态，避免在 effect 里同步 setState
  const [prevImageId, setPrevImageId] = useState(imageId);
  if (imageId !== prevImageId) {
    setPrevImageId(imageId);
    setLoading(true);
    setError(null);
  }

  useEffect(() => {
    let cancelled = false;
    void listImageUsage(imageId)
      .then((res) => {
        if (!cancelled) setItems(res.items);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : '加载使用位置失败');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [imageId]);

  return (
    <section aria-label="使用位置">
      <div className={styles.usageHead}>使用位置（{loading ? '…' : items.length}）</div>
      {loading ? (
        <Spin size="small" />
      ) : error ? (
        <Alert type="error" showIcon message={error} />
      ) : items.length === 0 ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂未被可访问的章节引用" />
      ) : (
        items.map((item) => (
          <div key={item.chapter_id} className={styles.usageItem}>
            <Link className={styles.usageProject} to={`/bids/${item.project_id}/write`}>
              {item.project_title || '未命名项目'}
            </Link>
            <div className={styles.usagePath}>
              {(item.outline_path?.length ? item.outline_path : [item.chapter_title || '未命名章节']).join(' / ')}
            </div>
          </div>
        ))
      )}
    </section>
  );
}
