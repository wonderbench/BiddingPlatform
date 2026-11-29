import { Input, Select, Switch } from 'antd';
import { useEffect, useState } from 'react';
import { getImageFacets, type ImageFacetsPublic } from '../../api/client';
import styles from './ImageLibraryPage.module.css';
import meta from './ImageLibraryMeta.module.css';
import type { ImageFilters, ImageSortKey } from './imageLibraryQuery';

const SORT_OPTIONS: { value: ImageSortKey; label: string }[] = [
  { value: 'recent', label: '最近上传' },
  { value: 'name', label: '名称排序' },
];

/** 检索栏：关键词（名称/说明/分类/标签）+ 标签 / 分类 / 未使用 / 排序。 */
export function ImageLibraryToolbar({
  filters,
  onChange,
  refreshKey,
}: {
  filters: ImageFilters;
  onChange: (patch: Partial<ImageFilters>) => void;
  /** 列表刷新后重取候选，使新标签/分类可选 */
  refreshKey: unknown;
}) {
  const [facets, setFacets] = useState<ImageFacetsPublic>({ tags: [], categories: [] });
  const [input, setInput] = useState(filters.q);

  // 外部筛选值变化（如重置）时在渲染期同步输入框
  const [prevQ, setPrevQ] = useState(filters.q);
  if (filters.q !== prevQ) {
    setPrevQ(filters.q);
    setInput(filters.q);
  }

  useEffect(() => {
    let cancelled = false;
    void getImageFacets()
      .then((res) => {
        if (!cancelled) setFacets(res);
      })
      .catch(() => {
        // 候选加载失败不影响检索本身
      });
    return () => {
      cancelled = true;
    };
  }, [refreshKey]);

  return (
    <div className={styles.toolbar}>
      <Input.Search
        className={styles.toolbarSearch}
        allowClear
        placeholder="检索名称、说明、标签、分类"
        value={input}
        onChange={(e) => setInput(e.target.value)}
        onSearch={(value) => onChange({ q: value.trim() })}
      />
      <Select
        className={meta.toolbarTag}
        allowClear
        showSearch
        placeholder="全部标签"
        value={filters.tag}
        options={facets.tags.map((t) => ({ value: t.tag, label: `${t.tag} (${t.count})` }))}
        onChange={(value) => onChange({ tag: value })}
      />
      <Select
        className={styles.toolbarSelect}
        allowClear
        placeholder="全部分类"
        value={filters.category}
        options={facets.categories.map((c) => ({ value: c, label: c }))}
        onChange={(value) => onChange({ category: value })}
      />
      <Select
        className={styles.toolbarSelect}
        value={filters.sort}
        options={SORT_OPTIONS}
        onChange={(value) => onChange({ sort: value })}
      />
      <label>
        <Switch
          size="small"
          checked={filters.unusedOnly}
          onChange={(checked) => onChange({ unusedOnly: checked })}
        />{' '}
        仅看未使用
      </label>
    </div>
  );
}
