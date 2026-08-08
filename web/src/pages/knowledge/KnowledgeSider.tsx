import { Spin } from 'antd';
import type { KnowledgeFacetsPublic } from '../../api/client';
import {
  CATEGORY_LABELS,
  KNOWLEDGE_CATEGORY_KEYS,
  SCOPE_FILTER_LABELS,
  type KnowledgeScopeFilter,
} from './knowledgeLabels';
import styles from './KnowledgeSider.module.css';

type Props = {
  loading: boolean;
  facets: KnowledgeFacetsPublic | null;
  scope: KnowledgeScopeFilter;
  category: string | undefined;
  onScopeChange: (scope: KnowledgeScopeFilter) => void;
  onCategoryChange: (category: string | undefined) => void;
};

function countFor(
  rows: { key: string; count: number }[] | undefined,
  key: string,
): number | undefined {
  const hit = rows?.find((r) => r.key === key);
  return hit?.count;
}

const SCOPES: KnowledgeScopeFilter[] = ['all', 'system', 'user'];

export function KnowledgeSider({
  loading,
  facets,
  scope,
  category,
  onScopeChange,
  onCategoryChange,
}: Props) {
  const showCategories = scope === 'all' || scope === 'system';

  return (
    <aside className={styles.sider}>
      <div className={styles.sectionHead}>空间</div>
      <Spin spinning={loading}>
        <ul className={styles.nav}>
          {SCOPES.map((key) => {
            const facetKey = key === 'all' ? 'all' : key;
            const count =
              key === 'all'
                ? facets?.scopes.reduce((sum, s) => sum + s.count, 0)
                : countFor(facets?.scopes, facetKey);
            return (
              <li key={key}>
                <button
                  type="button"
                  className={`${styles.navItem} ${scope === key ? styles.navItemActive : ''}`}
                  onClick={() => onScopeChange(key)}
                >
                  <span>{SCOPE_FILTER_LABELS[key]}</span>
                  {count != null ? <span className={styles.badge}>{count}</span> : null}
                </button>
              </li>
            );
          })}
        </ul>
      </Spin>

      {showCategories ? (
        <>
          <div className={styles.sectionHead}>类目</div>
          <Spin spinning={loading}>
            <ul className={styles.nav}>
              <li>
                <button
                  type="button"
                  className={`${styles.navItem} ${!category ? styles.navItemActive : ''}`}
                  onClick={() => onCategoryChange(undefined)}
                >
                  <span>全部类目</span>
                </button>
              </li>
              {KNOWLEDGE_CATEGORY_KEYS.filter((k) => k !== 'uncategorized').map((key) => {
                const count = countFor(facets?.categories, key);
                if (count === 0) return null;
                return (
                  <li key={key}>
                    <button
                      type="button"
                      className={`${styles.navItem} ${category === key ? styles.navItemActive : ''}`}
                      onClick={() => onCategoryChange(key)}
                    >
                      <span>{CATEGORY_LABELS[key]}</span>
                      {count != null ? <span className={styles.badge}>{count}</span> : null}
                    </button>
                  </li>
                );
              })}
            </ul>
          </Spin>
        </>
      ) : null}
    </aside>
  );
}
