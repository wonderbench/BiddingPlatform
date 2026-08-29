import {
  DeleteOutlined,
  DownloadOutlined,
  EditOutlined,
  PlusOutlined,
  SaveOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { Alert, App, Button, Dropdown, Empty, Input, Modal, Pagination, Select, Spin, Tag } from 'antd';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  ApiError,
  createDiagram,
  deleteDiagram,
  getDiagram,
  listDiagrams,
  listGalleries,
  listGalleryImages,
  publishDiagram,
  renameDiagram,
  saveDiagramSource,
  type DiagramProjectDetail,
  type DiagramProjectListPublic,
  type GalleryPublic,
} from '../../../api/client';
import { useAuth } from '../../../contexts/AuthContext';
import styles from './DiagramWorkspace.module.css';
import { renderMermaid, svgToPng, validateMermaidSource } from './mermaidRuntime';

const STATUS = {
  draft: { text: '草稿', color: 'default' },
  published: { text: '已发布', color: 'success' },
  modified: { text: '已修改', color: 'warning' },
} as const;

const SOURCE_SNIPPETS = [
  { key: 'process', label: '处理节点', source: 'A[处理步骤]' },
  { key: 'decision', label: '判定节点', source: 'B{是否合格}' },
  { key: 'terminal', label: '起止节点', source: 'C([结束])' },
  { key: 'edge', label: '连接线', source: 'A --> B' },
];

export function DiagramWorkspace({ onDirtyChange }: { onDirtyChange?: (dirty: boolean) => void }) {
  const { message, modal } = App.useApp();
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const [listing, setListing] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [projects, setProjects] = useState<NonNullable<DiagramProjectListPublic['items']>>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [detail, setDetail] = useState<DiagramProjectDetail | null>(null);
  const [source, setSource] = useState('');
  const [savedSource, setSavedSource] = useState('');
  const [previewSvg, setPreviewSvg] = useState('');
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [rendering, setRendering] = useState(false);
  const [saving, setSaving] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [galleries, setGalleries] = useState<GalleryPublic[]>([]);
  const [galleryId, setGalleryId] = useState<string>();
  const [contentVersion, setContentVersion] = useState(0);
  const [createOpen, setCreateOpen] = useState(false);
  const [renameOpen, setRenameOpen] = useState(false);
  const [nameInput, setNameInput] = useState('');
  const renderSequence = useRef(0);
  const initialProject = useRef(params.get('project'));
  const readOnly = user?.role === 'viewer';
  const dirty = detail !== null && source !== savedSource;

  const refreshList = useCallback(async (targetPage = 1) => {
    setListing(true);
    try {
      const data = await listDiagrams(50, (targetPage - 1) * 50);
      const items = data.items ?? [];
      setProjects(items);
      setTotal(data.total);
      setError(null);
      return items;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '流程图列表加载失败');
      return [];
    } finally {
      setListing(false);
    }
  }, []);

  const loadProject = useCallback(async (projectId: string) => {
    setLoading(true);
    setError(null);
    try {
      const row = await getDiagram(projectId);
      setDetail(row);
      setSource(row.source);
      setSavedSource(row.source);
      setGalleryId(row.published_gallery_id ?? undefined);
      if (row.published_gallery_id && row.published_image_id) {
        const images = await listGalleryImages(row.published_gallery_id);
        setContentVersion(images.find((item) => item.id === row.published_image_id)?.content_version ?? 0);
      } else {
        setContentVersion(0);
      }
      return true;
    } catch (err) {
      setDetail(null);
      setError(err instanceof ApiError ? err.message : '流程图加载失败');
      return false;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshList(1).then(async (items) => {
      try {
        setGalleries(await listGalleries());
      } catch (err) {
        message.error(err instanceof ApiError ? err.message : '图库列表加载失败');
      }
      const requested = initialProject.current;
      const requestedLoaded = requested ? await loadProject(requested) : false;
      const selected = requestedLoaded ? requested : items[0]?.id;
      if (selected) {
        setParams((current) => {
          current.set('tab', 'diagram');
          current.set('project', selected);
          return current;
        }, { replace: true });
        if (!requestedLoaded) void loadProject(selected);
      } else if (requested) {
        setError(null);
        setParams((current) => {
          current.delete('project');
          return current;
        }, { replace: true });
      }
    });
  }, [loadProject, message, refreshList, setParams]);

  useEffect(() => {
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      if (!dirty) return;
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirty]);

  useEffect(() => {
    onDirtyChange?.(dirty);
    return () => onDirtyChange?.(false);
  }, [dirty, onDirtyChange]);

  useEffect(() => {
    const sequence = ++renderSequence.current;
    const timer = window.setTimeout(() => {
      const validationError = validateMermaidSource(source);
      if (validationError) {
        setPreviewSvg('');
        setPreviewError(validationError);
        return;
      }
      if (!source.trim()) {
        setPreviewSvg('');
        setPreviewError(null);
        return;
      }
      setRendering(true);
      void renderMermaid(source)
        .then((svg) => {
          if (sequence !== renderSequence.current) return;
          setPreviewSvg(svg);
          setPreviewError(null);
        })
        .catch((err: unknown) => {
          if (sequence !== renderSequence.current) return;
          setPreviewSvg('');
          setPreviewError(err instanceof Error ? err.message : 'Mermaid 语法错误');
        })
        .finally(() => {
          if (sequence === renderSequence.current) setRendering(false);
        });
    }, 350);
    return () => window.clearTimeout(timer);
  }, [source]);

  const eligibleGalleries = useMemo(
    () => galleries.filter((item) => item.scope === 'user' && item.user_id === detail?.user_id),
    [detail?.user_id, galleries],
  );

  const selectProject = (projectId: string) => {
    if (projectId === detail?.id) return;
    const proceed = () => {
      setParams((current) => {
        current.set('tab', 'diagram');
        current.set('project', projectId);
        return current;
      });
      void loadProject(projectId);
    };
    if (!dirty) return proceed();
    modal.confirm({
      title: '放弃未暂存修改？',
      content: '切换项目会丢失当前编辑内容。',
      onOk: () => {
        setSavedSource(source);
        proceed();
      },
    });
  };

  const openCreate = () => {
    const open = () => {
      setNameInput('未命名流程图');
      setCreateOpen(true);
    };
    if (!dirty) return open();
    modal.confirm({
      title: '放弃未暂存修改？',
      content: '新建流程图会离开当前编辑内容。',
      onOk: open,
    });
  };

  const createProject = async () => {
    const name = nameInput.trim();
    if (!name) return;
    try {
      const row = await createDiagram(name);
      setCreateOpen(false);
      setNameInput('');
      setPage(1);
      await refreshList(1);
      setParams((current) => {
        current.set('tab', 'diagram');
        current.set('project', row.id);
        return current;
      });
      await loadProject(row.id);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '创建失败');
    }
  };

  const save = async () => {
    if (!detail) return;
    setSaving(true);
    try {
      const result = await saveDiagramSource(detail.id, source, detail.source_version);
      const fresh = await getDiagram(detail.id);
      setDetail(fresh);
      setSavedSource(source);
      setProjects((items) => items.map((item) => item.id === fresh.id ? { ...item, ...fresh } : item));
      message.success(`已暂存版本 ${result.source_version}`);
    } catch (err) {
      if (err instanceof ApiError && err.code === 40988) {
        setError('版本冲突：服务器源码已变化，请刷新后再编辑。');
      }
      message.error(err instanceof ApiError ? err.message : '暂存失败');
    } finally {
      setSaving(false);
    }
  };

  const publish = async () => {
    if (!detail || !galleryId || dirty || !previewSvg || previewError) return;
    setPublishing(true);
    try {
      const png = await svgToPng(previewSvg);
      const result = await publishDiagram(detail.id, {
        galleryId,
        expectedSourceVersion: detail.source_version,
        expectedPublishVersion: detail.publish_version,
        expectedContentVersion: contentVersion,
        png,
        idempotencyKey: crypto.randomUUID(),
      });
      const fresh = await getDiagram(detail.id);
      setDetail(fresh);
      setContentVersion(result.image.content_version);
      await refreshList(page);
      message.success('已发布到图片库');
    } catch (err) {
      if (err instanceof ApiError && err.code === 40988) {
        setError('发布冲突：源码、发布图或关联版本已变化，请刷新后重试。');
      }
      message.error(err instanceof Error ? err.message : '发布失败');
    } finally {
      setPublishing(false);
    }
  };

  const download = async (kind: 'source' | 'png') => {
    if (!detail) return;
    const blob = kind === 'source'
      ? new Blob([source], { type: 'text/plain;charset=utf-8' })
      : await svgToPng(previewSvg);
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `${detail.name}.${kind === 'source' ? 'mmd' : 'png'}`;
    anchor.click();
    URL.revokeObjectURL(url);
  };

  const remove = () => {
    if (!detail) return;
    modal.confirm({
      title: '删除流程图项目？',
      content: '仅删除可编辑源码，已发布 PNG 和章节引用会保留。',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await deleteDiagram(detail.id);
          setDetail(null);
          const items = await refreshList(page);
          const next = items[0]?.id;
          setParams((current) => {
            current.delete('project');
            return current;
          });
          if (next) selectProject(next);
        } catch (err) {
          message.error(err instanceof ApiError ? err.message : '删除失败');
        }
      },
    });
  };

  if (listing && projects.length === 0) return <div className={styles.centerState}><Spin /></div>;
  if (error && projects.length === 0) return <div className={styles.centerState}><Alert type="error" title={error} action={<Button onClick={() => void refreshList(page)}>重试</Button>} /></div>;

  return (
    <div className={styles.workspace}>
      <aside className={styles.sidebar}>
        <div className={styles.sidebarHeader}>
          <strong>流程图</strong>
          {!readOnly && <Button size="small" type="text" icon={<PlusOutlined />} onClick={openCreate} />}
        </div>
        <div className={styles.projectList}>
          {projects.length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无流程图" /> : projects.map((item) => (
            <button key={item.id} className={`${styles.projectButton} ${detail?.id === item.id ? styles.projectActive : ''}`} onClick={() => selectProject(item.id)}>
              <div>{item.name}</div>
              <div className={styles.projectMeta}><span>v{item.source_version}</span><Tag color={STATUS[item.status].color}>{STATUS[item.status].text}</Tag></div>
            </button>
          ))}
        </div>
        {total > 50 && <Pagination className={styles.pagination} simple current={page} pageSize={50} total={total} onChange={(next) => { setPage(next); void refreshList(next); }} />}
      </aside>
      <section className={styles.editor}>
        {loading ? <div className={styles.centerState}><Spin /></div> : !detail ? <div className={styles.centerState}><Empty description="选择或新建流程图" /></div> : (
          <>
            <div className={styles.editorHeader}>
              <div className={styles.editorTitle}>{detail.name} {dirty && <Tag color="warning">未暂存</Tag>}</div>
              <div className={styles.actions}>
                <Dropdown
                  menu={{ items: [
                    { key: 'source', label: '导出 .mmd' },
                    { key: 'png', label: '导出 PNG', disabled: !previewSvg || Boolean(previewError) },
                  ], onClick: ({ key }) => void download(key as 'source' | 'png') }}
                >
                  <Button icon={<DownloadOutlined />}>导出</Button>
                </Dropdown>
                {!readOnly && <Button icon={<EditOutlined />} onClick={() => { setNameInput(detail.name); setRenameOpen(true); }}>重命名</Button>}
                {!readOnly && <Button icon={<DeleteOutlined />} danger onClick={remove}>删除</Button>}
                {!readOnly && <Button icon={<SaveOutlined />} loading={saving} disabled={!dirty} onClick={() => void save()}>暂存</Button>}
                {!readOnly && <Select placeholder="发布到图库" value={galleryId} disabled={Boolean(detail.published_gallery_id)} options={eligibleGalleries.map((item) => ({ label: item.name, value: item.id }))} onChange={setGalleryId} style={{ width: 160 }} />}
                {!readOnly && <Button type="primary" icon={<UploadOutlined />} loading={publishing} disabled={dirty || !source.trim() || Boolean(previewError) || !previewSvg || !galleryId} onClick={() => void publish()}>发布 PNG</Button>}
              </div>
            </div>
            {error && <Alert type="error" title={error} closable onClose={() => setError(null)} />}
            <div className={styles.panes}>
              <div className={styles.sourcePane}>
                {!readOnly && <Dropdown menu={{ items: SOURCE_SNIPPETS.map(({ key, label }) => ({ key, label })), onClick: ({ key }) => { const snippet = SOURCE_SNIPPETS.find((item) => item.key === key); if (snippet) setSource((current) => `${current.trimEnd()}${current.trim() ? '\n' : ''}${snippet.source}\n`); } }}><Button size="small">插入片段</Button></Dropdown>}
                <Input.TextArea className={styles.sourceArea} value={source} readOnly={readOnly} maxLength={50_000} onChange={(event) => setSource(event.target.value)} />
              </div>
              <div className={styles.previewPane}>
                <Spin spinning={rendering}>
                  {previewError ? <Alert type="error" title="预览失败" description={previewError} /> : !source.trim() ? <Empty description="空白源码可暂存，不可发布" /> : <div className={styles.previewCanvas} dangerouslySetInnerHTML={{ __html: previewSvg }} />}
                </Spin>
              </div>
            </div>
          </>
        )}
      </section>
      <Modal title="新建流程图" open={createOpen} onCancel={() => setCreateOpen(false)} onOk={() => void createProject()} okButtonProps={{ disabled: !nameInput.trim() }}><Input maxLength={80} value={nameInput} onChange={(event) => setNameInput(event.target.value)} /></Modal>
      <Modal title="重命名流程图" open={renameOpen} onCancel={() => setRenameOpen(false)} onOk={async () => { if (!detail || !nameInput.trim()) return; try { const renamed = await renameDiagram(detail.id, nameInput.trim()); setDetail({ ...detail, ...renamed }); setRenameOpen(false); await refreshList(page); } catch (err) { message.error(err instanceof ApiError ? err.message : '重命名失败'); } }} okButtonProps={{ disabled: !nameInput.trim() }}><Input maxLength={80} value={nameInput} onChange={(event) => setNameInput(event.target.value)} /></Modal>
    </div>
  );
}
