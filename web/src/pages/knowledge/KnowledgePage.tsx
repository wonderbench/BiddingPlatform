import { App, Button, Select, Upload } from 'antd';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  ApiError,
  deleteKnowledge,
  getKnowledgeContent,
  getKnowledgeFacets,
  listKnowledge,
  reparseKnowledge,
  uploadKnowledge,
  type KnowledgeFacetsPublic,
  type KnowledgeItemPublic,
} from '../../api/client';
import { EmptyGuide } from '../../components/EmptyGuide';
import {
  UPLOAD_CATEGORY_OPTIONS,
  type KnowledgeScopeFilter,
} from './knowledgeLabels';
import styles from './KnowledgePage.module.css';
import { KnowledgePreviewDrawer } from './KnowledgePreviewDrawer';
import { KnowledgeSider } from './KnowledgeSider';
import { KnowledgeTable } from './KnowledgeTable';
import { KnowledgeToolbar } from './KnowledgeToolbar';

function parseScope(raw: string | null): KnowledgeScopeFilter {
  if (raw === 'system' || raw === 'user' || raw === 'all') return raw;
  return 'system';
}

export function KnowledgePage() {
  const { message } = App.useApp();
  const [searchParams, setSearchParams] = useSearchParams();

  const [scope, setScope] = useState<KnowledgeScopeFilter>(() =>
    parseScope(searchParams.get('scope')),
  );
  const [category, setCategory] = useState<string | undefined>(
    () => searchParams.get('category') || undefined,
  );
  const [query, setQuery] = useState(() => searchParams.get('q') || '');
  const [searchInput, setSearchInput] = useState(() => searchParams.get('q') || '');
  const [status, setStatus] = useState<KnowledgeItemPublic['status'] | undefined>(undefined);

  const [list, setList] = useState<KnowledgeItemPublic[]>([]);
  const [facets, setFacets] = useState<KnowledgeFacetsPublic | null>(null);
  const [loading, setLoading] = useState(true);
  const [facetsLoading, setFacetsLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [uploadCategory, setUploadCategory] = useState<string | undefined>(undefined);

  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewTitle, setPreviewTitle] = useState('');
  const [previewContent, setPreviewContent] = useState('');
  const [previewLoading, setPreviewLoading] = useState(false);
  const [retryingId, setRetryingId] = useState<string | null>(null);
  const [siderCollapsed, setSiderCollapsed] = useState(false);

  const pollRef = useRef<number | null>(null);
  const previewFromQueryRef = useRef<string | null>(null);
  const scopeDefaultedRef = useRef(false);
  const searchDebounceRef = useRef<number | null>(null);

  const listParams = useMemo(() => {
    const p: Parameters<typeof listKnowledge>[0] = {};
    if (scope !== 'all') p.scope = scope;
    if (category) p.category = category;
    if (status) p.status = status;
    if (query.trim()) p.q = query.trim();
    return p;
  }, [scope, category, status, query]);

  const fetchFacets = useCallback(async () => {
    try {
      const data = await getKnowledgeFacets();
      setFacets(data);
      if (!scopeDefaultedRef.current && !searchParams.get('scope')) {
        const systemCount = data.scopes.find((s) => s.key === 'system')?.count ?? 0;
        if (systemCount === 0) {
          setScope('user');
        }
        scopeDefaultedRef.current = true;
      }
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '加载分类统计失败');
    } finally {
      setFacetsLoading(false);
    }
  }, [message, searchParams]);

  // URL 参数变化会重新触发分类统计请求，此时在渲染期同步回到加载态
  const [prevSearchParams, setPrevSearchParams] = useState(searchParams);
  if (searchParams !== prevSearchParams) {
    setPrevSearchParams(searchParams);
    setFacetsLoading(true);
  }

  const loadFacets = useCallback(async () => {
    setFacetsLoading(true);
    await fetchFacets();
  }, [fetchFacets]);

  const fetchList = useCallback(
    async (quiet = false) => {
      try {
        const items = await listKnowledge(listParams);
        setList(items);
      } catch (err) {
        if (!quiet) {
          message.error(err instanceof ApiError ? err.message : '加载失败');
        }
      } finally {
        if (!quiet) setLoading(false);
      }
    },
    [listParams, message],
  );

  // 筛选条件变化会重新触发列表请求，此时在渲染期同步回到加载态
  const [prevListParams, setPrevListParams] = useState(listParams);
  if (listParams !== prevListParams) {
    setPrevListParams(listParams);
    setLoading(true);
  }

  const reload = useCallback(
    async (quiet = false) => {
      if (!quiet) setLoading(true);
      await fetchList(quiet);
    },
    [fetchList],
  );

  useEffect(() => {
    // 经微任务调度，保证 setState 发生在异步回调而非 effect 同步段
    void Promise.resolve().then(fetchFacets);
  }, [fetchFacets]);

  useEffect(() => {
    void Promise.resolve().then(() => fetchList());
  }, [fetchList]);

  // URL 同步 scope / category / q（保留 preview 等其它参数）
  useEffect(() => {
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (scope === 'system') next.delete('scope');
        else next.set('scope', scope);
        if (category) next.set('category', category);
        else next.delete('category');
        if (query.trim()) next.set('q', query.trim());
        else next.delete('q');
        return next;
      },
      { replace: true },
    );
  }, [scope, category, query, setSearchParams]);

  // 检索防抖 300ms
  useEffect(() => {
    if (searchDebounceRef.current != null) {
      window.clearTimeout(searchDebounceRef.current);
    }
    searchDebounceRef.current = window.setTimeout(() => {
      setQuery(searchInput);
    }, 300);
    return () => {
      if (searchDebounceRef.current != null) {
        window.clearTimeout(searchDebounceRef.current);
      }
    };
  }, [searchInput]);

  useEffect(() => {
    const hasProcessing = list.some((it) => it.status === 'processing');
    if (!hasProcessing) {
      if (pollRef.current != null) {
        window.clearInterval(pollRef.current);
        pollRef.current = null;
      }
      return;
    }
    if (pollRef.current != null) return;
    pollRef.current = window.setInterval(() => {
      void reload(true);
      void loadFacets();
    }, 2500);
    return () => {
      if (pollRef.current != null) {
        window.clearInterval(pollRef.current);
        pollRef.current = null;
      }
    };
  }, [list, reload, loadFacets]);

  const openPreview = useCallback(
    async (row: KnowledgeItemPublic) => {
      setPreviewOpen(true);
      setPreviewTitle(row.title);
      setPreviewContent('');
      setPreviewLoading(true);
      try {
        const data = await getKnowledgeContent(row.id);
        setPreviewTitle(data.title);
        setPreviewContent(data.content);
      } catch (err) {
        message.error(err instanceof ApiError ? err.message : '预览失败');
        setPreviewOpen(false);
      } finally {
        setPreviewLoading(false);
      }
    },
    [message],
  );

  useEffect(() => {
    const previewId = searchParams.get('preview');
    if (!previewId || loading) return;
    if (previewFromQueryRef.current === previewId) return;
    const row = list.find((it) => it.id === previewId);
    if (!row) {
      if (list.length > 0 || query || category || status) {
        message.warning('未找到对应知识条目');
        previewFromQueryRef.current = previewId;
        const next = new URLSearchParams(searchParams);
        next.delete('preview');
        setSearchParams(next, { replace: true });
      }
      return;
    }
    previewFromQueryRef.current = previewId;
    // oxlint-disable-next-line react/set-state-in-effect -- URL 的 preview 参数需在列表加载后同步为抽屉状态，属外部状态同步
    void openPreview(row);
  }, [searchParams, list, loading, message, setSearchParams, openPreview, query, category, status]);

  const closePreview = () => {
    setPreviewOpen(false);
    if (searchParams.has('preview')) {
      const next = new URLSearchParams(searchParams);
      next.delete('preview');
      setSearchParams(next, { replace: true });
    }
  };

  const onRetry = async (row: KnowledgeItemPublic) => {
    setRetryingId(row.id);
    try {
      await reparseKnowledge(row.id);
      message.success('已重新排队解析');
      await reload(true);
      await loadFacets();
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '重试失败');
    } finally {
      setRetryingId(null);
    }
  };

  const onDelete = async (row: KnowledgeItemPublic) => {
    try {
      await deleteKnowledge(row.id);
      message.success('已删除');
      await reload();
      await loadFacets();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        message.error(err.message || '资料仍被项目或章节引用，无法删除');
        return;
      }
      message.error(err instanceof ApiError ? err.message : '删除失败');
    }
  };

  const handleScopeChange = (next: KnowledgeScopeFilter) => {
    setScope(next);
    if (next === 'user') {
      setCategory(undefined);
    }
  };

  const clearFilters = () => {
    setSearchInput('');
    setQuery('');
    setStatus(undefined);
    setCategory(undefined);
  };

  const hasActiveFilters = Boolean(query.trim() || status || category);
  const showToolbarCategory = scope === 'user';

  return (
    <div className={`${styles.shell} ${siderCollapsed ? styles.shellCollapsed : ''}`}>
      <KnowledgeSider
        loading={facetsLoading}
        facets={facets}
        scope={scope}
        category={category}
        collapsed={siderCollapsed}
        onCollapsedChange={setSiderCollapsed}
        onScopeChange={handleScopeChange}
        onCategoryChange={setCategory}
      />

      <main className={styles.main}>
        <div className={styles.head}>
          <h1 className={styles.title}>知识库</h1>
          <div className={styles.uploadRow}>
            <Select
              allowClear
              placeholder="分类"
              className={styles.uploadCategory}
              value={uploadCategory}
              options={UPLOAD_CATEGORY_OPTIONS}
              onChange={(v) => setUploadCategory(v)}
            />
            <Upload
              beforeUpload={(file) => {
                void (async () => {
                  setUploading(true);
                  try {
                    await uploadKnowledge(file, uploadCategory ?? null);
                    message.success('上传成功');
                    await reload();
                    await loadFacets();
                  } catch (err) {
                    message.error(err instanceof ApiError ? err.message : '上传失败');
                  } finally {
                    setUploading(false);
                  }
                })();
                return false;
              }}
              showUploadList={false}
              accept=".md,.txt,.pdf,.markdown,.docx"
              disabled={uploading}
            >
              <Button type="primary" loading={uploading}>
                上传资料
              </Button>
            </Upload>
          </div>
        </div>

        <div className={styles.content}>
          <p className={styles.hint}>支持 md/txt/pdf/docx，单文件 ≤100MB。</p>

          <KnowledgeToolbar
            searchInput={searchInput}
            onSearchInputChange={setSearchInput}
            onSearch={(v) => {
              setSearchInput(v);
              setQuery(v);
            }}
            status={status}
            onStatusChange={setStatus}
            category={category}
            onCategoryChange={setCategory}
            showCategorySelect={showToolbarCategory}
          />

          {list.length === 0 && !loading ? (
            <EmptyGuide
              description={hasActiveFilters ? '无匹配资料' : '暂无资料'}
              primaryText={hasActiveFilters ? '清除筛选' : '上传资料'}
              onPrimary={() => {
                if (hasActiveFilters) clearFilters();
                else message.info('请使用右上角上传');
              }}
            />
          ) : (
            <KnowledgeTable
              list={list}
              loading={loading}
              retryingId={retryingId}
              onPreview={(row) => void openPreview(row)}
              onRetry={(row) => void onRetry(row)}
              onDelete={(row) => void onDelete(row)}
            />
          )}
        </div>
      </main>

      <KnowledgePreviewDrawer
        open={previewOpen}
        title={previewTitle}
        content={previewContent}
        loading={previewLoading}
        onClose={closePreview}
      />
    </div>
  );
}
