import type { ReactNode } from 'react';
import {
  AppstoreOutlined,
  BookOutlined,
  FolderOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { Spin, Tooltip } from 'antd';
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
  collapsed: boolean;
  onCollapsedChange: (collapsed: boolean) => void;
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

const SCOPE_ICONS: Record<KnowledgeScopeFilter, ReactNode> = {
  all: <AppstoreOutlined />,
  system: <BookOutlined />,
  user: <UserOutlined />,
};

export function KnowledgeSider({
  loading,
  facets,
  scope,
  category,
  collapsed,
  onCollapsedChange,
  onScopeChange,
  onCategoryChange,
}: Props) {
  const showCategories = scope === 'all' || scope === 'system';

  return (
    <aside className={`${styles.sider} ${collapsed ? styles.siderCollapsed : ''}`}>
      <div className={styles.siderHead}>
        {!collapsed ? <span className={styles.siderTitle}>筛选</span> : null}
        <Tooltip title={collapsed ? '展开侧栏' : '收起侧栏'}>
          <button
            type="button"
            className={styles.collapseBtn}
            aria-label={collapsed ? '展开侧栏' : '收起侧栏'}
            onClick={() => onCollapsedChange(!collapsed)}
          >
            {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
          </button>
        </Tooltip>
      </div>

      <div className={styles.siderBody}>
        {collapsed ? (
          <Spin spinning={loading}>
            <div className={styles.collapsedRail}>
              {SCOPES.map((key) => (
                <Tooltip key={key} title={SCOPE_FILTER_LABELS[key]} placement="right">
                  <button
                    type="button"
                    className={`${styles.collapsedItem} ${scope === key ? styles.collapsedItemActive : ''}`}
                    onClick={() => onScopeChange(key)}
                  >
                    {SCOPE_ICONS[key]}
                  </button>
                </Tooltip>
              ))}
            </div>
          </Spin>
        ) : (
          <>
            <section className={styles.group}>
              <div className={styles.sectionHead}>
                <span className={styles.sectionHeadMark} aria-hidden />
                空间
              </div>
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
                          <span className={styles.navItemIcon}>{SCOPE_ICONS[key]}</span>
                          <span className={styles.navItemLabel}>{SCOPE_FILTER_LABELS[key]}</span>
                          {count != null ? <span className={styles.badge}>{count}</span> : null}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </Spin>
            </section>

            {showCategories ? (
              <section className={styles.group}>
                <div className={styles.sectionHead}>
                  <span className={styles.sectionHeadMark} aria-hidden />
                  类目
                </div>
                <Spin spinning={loading}>
                  <ul className={`${styles.nav} ${styles.navNested}`}>
                    <li>
                      <button
                        type="button"
                        className={`${styles.navItem} ${!category ? styles.navItemActive : ''}`}
                        onClick={() => onCategoryChange(undefined)}
                      >
                        <span className={styles.navItemIcon}>
                          <FolderOutlined />
                        </span>
                        <span className={styles.navItemLabel}>全部类目</span>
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
                            <span className={styles.navItemIcon}>
                              <FolderOutlined />
                            </span>
                            <span className={styles.navItemLabel}>{CATEGORY_LABELS[key]}</span>
                            {count != null ? <span className={styles.badge}>{count}</span> : null}
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                </Spin>
              </section>
            ) : null}
          </>
        )}
      </div>
    </aside>
  );
}
