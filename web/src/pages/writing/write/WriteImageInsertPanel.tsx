import { App, Button, Empty, Select, Spin, Tag } from 'antd';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ApiError,
  getImageFacets,
  searchGalleryImages,
  type GalleryImagePublic,
  type ImageFacetsPublic,
} from '../../../api/client';
import { AuthImage } from '../../../components/AuthImage';
import styles from './WritePage.module.css';

export function WriteImageInsertPanel({
  keywords,
  keywordsLoading,
  onRefreshKeywords,
  onInsert,
  onClose,
}: {
  keywords: string[];
  keywordsLoading?: boolean;
  onRefreshKeywords?: () => void;
  onInsert: (image: GalleryImagePublic) => void;
  onClose: () => void;
}) {
  const { message } = App.useApp();
  const [loading, setLoading] = useState(false);
  const [images, setImages] = useState<GalleryImagePublic[]>([]);
  const [activeKw, setActiveKw] = useState<string | null>(keywords[0] ?? null);
  const [tag, setTag] = useState<string | undefined>(undefined);
  const [facets, setFacets] = useState<ImageFacetsPublic>({ tags: [], categories: [] });

  useEffect(() => {
    // 标签候选加载失败不影响关键词检索
    void getImageFacets()
      .then(setFacets)
      .catch(() => undefined);
  }, []);

  // 关键词列表变化时默认选中第一个（渲染期调整，避免在 effect 内同步 setState）
  const [prevKeywords, setPrevKeywords] = useState(keywords);
  if (prevKeywords !== keywords) {
    setPrevKeywords(keywords);
    setActiveKw(keywords[0] ?? null);
  }

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      setLoading(true);
      try {
        // 跨可访问图库（含系统预置）检索：关键词覆盖名称/说明/分类/标签，可叠加标签筛选
        const imgs = await searchGalleryImages({ q: activeKw ?? undefined, tag });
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
  }, [activeKw, tag, message]);

  return (
    <div className={styles.imageFloat} aria-label="插入图片">
      <div className={styles.imageFloatInner}>
        <div className={styles.imageKwBlock}>
          <div className={styles.imageKwHead}>
            <span className={styles.imageKwLabel}>关键词</span>
            {onRefreshKeywords ? (
              <Button
                type="link"
                size="small"
                loading={keywordsLoading}
                onClick={onRefreshKeywords}
              >
                AI 推荐
              </Button>
            ) : null}
          </div>
          <div className={styles.imageKwList}>
            {keywordsLoading && keywords.length === 0 ? (
              <span className={styles.scoreEmpty}>
                <Spin size="small" /> 生成关键词…
              </span>
            ) : keywords.length === 0 ? (
              <span className={styles.scoreEmpty}>暂无关键词，可点「AI 推荐」或先完善正文</span>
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
        <Select
          size="small"
          allowClear
          showSearch
          placeholder="按标签筛选"
          value={tag}
          onChange={setTag}
          options={facets.tags.map((t) => ({ value: t.tag, label: `${t.tag} (${t.count})` }))}
          style={{ width: '100%', marginBottom: 'var(--space-8)' }}
        />
        <div className={styles.imageGalleryHead}>
          <span>图库（系统 + 个人）{activeKw ? ` · ${activeKw}` : ''}</span>
          <Link to="/assets/images">管理</Link>
        </div>
        <div className={styles.imageGalleryBody}>
          {loading ? (
            <div className={styles.hint}>
              <Spin size="small" /> 图片加载中
            </div>
          ) : images.length === 0 ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                <span>
                  {activeKw ? `未找到与「${activeKw}」匹配的图片，` : '暂无图片，'}
                  请先到 <Link to="/assets/images">图片库</Link> 查看，或换个关键词
                </span>
              }
            />
          ) : (
            <div className={styles.imageGrid}>
              {images.slice(0, 24).map((img) => (
                <button
                  key={img.id}
                  type="button"
                  className={styles.imageThumb}
                  title={img.category ? `${img.name}（${img.category}）` : img.name}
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
