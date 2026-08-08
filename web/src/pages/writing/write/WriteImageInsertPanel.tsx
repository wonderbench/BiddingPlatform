import { Button, Empty, Spin, Tag, message } from 'antd';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ApiError,
  listGalleries,
  listGalleryImages,
  type GalleryImagePublic,
} from '../../../api/client';
import { AuthImage } from '../../../components/AuthImage';
import styles from './WritePage.module.css';

export function WriteImageInsertPanel({
  keywords,
  onInsert,
  onClose,
}: {
  keywords: string[];
  onInsert: (image: GalleryImagePublic) => void;
  onClose: () => void;
}) {
  const [loading, setLoading] = useState(false);
  const [images, setImages] = useState<GalleryImagePublic[]>([]);
  const [activeKw, setActiveKw] = useState<string | null>(keywords[0] ?? null);

  useEffect(() => {
    setActiveKw(keywords[0] ?? null);
  }, [keywords]);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      setLoading(true);
      try {
        const galleries = await listGalleries();
        const first = galleries[0];
        if (!first) {
          if (!cancelled) setImages([]);
          return;
        }
        const imgs = await listGalleryImages(first.id);
        if (!cancelled) setImages(imgs.filter((i) => i.status === 'ready'));
      } catch (e) {
        if (!cancelled) {
          setImages([]);
          message.error(e instanceof ApiError ? e.message : '加载图库失败');
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const filtered = activeKw
    ? images.filter((img) => img.name.includes(activeKw) || activeKw.includes(img.name.slice(0, 4)))
    : images;
  const showList = filtered.length > 0 ? filtered : images;

  return (
    <div className={styles.imageFloat} aria-label="插入图片">
      <div className={styles.imageFloatInner}>
        <div className={styles.imageKwBlock}>
          <div className={styles.imageKwLabel}>关键词：</div>
          <div className={styles.imageKwList}>
            {keywords.length === 0 ? (
              <span className={styles.scoreEmpty}>暂无关键词，可先完善本段正文</span>
            ) : (
              keywords.map((kw) => (
                <Tag
                  key={kw}
                  color={kw === activeKw ? 'processing' : 'default'}
                  className={styles.imageKwTag}
                  onClick={() => setActiveKw(kw)}
                >
                  {kw}
                </Tag>
              ))
            )}
          </div>
        </div>
        <div className={styles.imageGalleryHead}>
          <span>个人图库</span>
          <Link to="/assets/images">管理</Link>
        </div>
        <div className={styles.imageGalleryBody}>
          {loading ? (
            <div className={styles.hint}>
              <Spin size="small" /> 图片加载中
            </div>
          ) : showList.length === 0 ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                <span>
                  暂无图片，请先到 <Link to="/assets/images">图片库</Link> 上传
                </span>
              }
            />
          ) : (
            <div className={styles.imageGrid}>
              {showList.slice(0, 24).map((img) => (
                <button
                  key={img.id}
                  type="button"
                  className={styles.imageThumb}
                  title={img.name}
                  onClick={() => onInsert(img)}
                >
                  <AuthImage src={img.url} alt={img.name} />
                </button>
              ))}
            </div>
          )}
        </div>
        <div className={styles.sidePanelFooter}>
          <Button size="small" onClick={onClose}>
            关闭
          </Button>
        </div>
      </div>
    </div>
  );
}
