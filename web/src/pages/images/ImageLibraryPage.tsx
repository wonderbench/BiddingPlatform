import {
  DeleteOutlined,
  EditOutlined,
  FileWordOutlined,
  FolderOpenOutlined,
  PictureOutlined,
  PlusOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import {
  Button,
  Empty,
  Form,
  Input,
  Modal,
  Pagination,
  Select,
  Spin,
  Tag,
  Upload,
  message,
} from 'antd';
import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ApiError,
  createGallery,
  deleteGallery,
  deleteGalleryImage,
  listGalleries,
  listGalleryImages,
  updateGallery,
  uploadGalleryImage,
} from '../../api/client';
import { AuthImage } from '../../components/AuthImage';
import styles from './ImageLibraryPage.module.css';
import {
  mapGallery,
  mapImage,
  type GalleryImage,
  type ImageGallery,
} from './imageLibraryMappers';
import {
  ImageLibraryCreateModal,
  ImageLibraryRenameModal,
  ImageLibrarySider,
} from './ImageLibrarySider';

export function ImageLibraryPage() {
  const [loading, setLoading] = useState(true);
  const [galleries, setGalleries] = useState<ImageGallery[]>([]);
  const [images, setImages] = useState<GalleryImage[]>([]);
  const [imagesLoading, setImagesLoading] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [editMode, setEditMode] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [renameOpen, setRenameOpen] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [searchInput, setSearchInput] = useState('');
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState<string | undefined>(undefined);
  const [form] = Form.useForm();
  const [renameForm] = Form.useForm();

  const loadGalleries = useCallback(async () => {
    setLoading(true);
    try {
      const rows = await listGalleries();
      const mapped = rows.map(mapGallery);
      setGalleries(mapped);
      // 有系统图库时默认选中，便于直接检索预置素材
      setSelectedId((prev) => {
        if (prev && mapped.some((g) => g.id === prev)) return prev;
        return mapped[0]?.id ?? null;
      });
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '加载图库失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadGalleries();
  }, [loadGalleries]);

  const selected = galleries.find((g) => g.id === selectedId) ?? null;
  const isSystem = selected?.scope === 'system';

  const loadImages = useCallback(
    async (galleryId: string, q: string, cat?: string) => {
      setImagesLoading(true);
      try {
        const rows = await listGalleryImages(galleryId, {
          q: q || undefined,
          category: cat,
        });
        setImages(rows.map(mapImage));
      } catch (err) {
        message.error(err instanceof ApiError ? err.message : '加载图片失败');
        setImages([]);
      } finally {
        setImagesLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    if (selectedId) {
      void loadImages(selectedId, query, category);
    } else {
      setImages([]);
    }
  }, [selectedId, query, category, loadImages]);

  const categoryOptions = useMemo(() => {
    const set = new Set<string>();
    for (const img of images) {
      if (img.category) set.add(img.category);
    }
    // 系统图库已知分类兜底，避免筛选后选项被清空
    if (isSystem) {
      set.add('沥青');
      set.add('水泥');
    }
    return [...set].sort().map((value) => ({ value, label: value }));
  }, [images, isSystem]);

  const pageImages = images.slice((page - 1) * pageSize, page * pageSize);

  const resetFilters = () => {
    setQuery('');
    setSearchInput('');
    setCategory(undefined);
    setPage(1);
    setEditMode(false);
  };

  const createGalleryHandler = async () => {
    const values = await form.validateFields();
    try {
      const row = await createGallery({ name: values.name.trim() });
      const item = mapGallery(row);
      setGalleries((prev) => {
        const system = prev.filter((g) => g.scope === 'system');
        const users = prev.filter((g) => g.scope !== 'system');
        return [...system, item, ...users];
      });
      setSelectedId(item.id);
      setCreateOpen(false);
      resetFilters();
      message.success('图库已创建');
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '创建失败');
    }
  };

  const renameGallery = async () => {
    if (!selected || selected.scope === 'system') return;
    const values = await renameForm.validateFields();
    try {
      const row = await updateGallery(selected.id, { name: values.name.trim() });
      setGalleries((prev) =>
        prev.map((g) => (g.id === selected.id ? mapGallery(row) : g)),
      );
      setRenameOpen(false);
      message.success('已重命名');
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '重命名失败');
    }
  };

  const deleteGalleryHandler = (id: string) => {
    const target = galleries.find((g) => g.id === id);
    if (target?.scope === 'system') {
      message.warning('系统图库不可删除');
      return;
    }
    Modal.confirm({
      title: '删除图库',
      content: '删除后图库内图片将一并移除，是否继续？',
      okType: 'danger',
      onOk: async () => {
        try {
          await deleteGallery(id);
          setGalleries((prev) => prev.filter((g) => g.id !== id));
          setImages((prev) => prev.filter((img) => img.galleryId !== id));
          if (selectedId === id) setSelectedId(null);
          message.success('图库已删除');
        } catch (err) {
          message.error(err instanceof ApiError ? err.message : '删除失败');
        }
      },
    });
  };

  const addImages = async (files: File[]) => {
    if (!selectedId || isSystem) return;
    let ok = 0;
    for (const file of files) {
      try {
        const row = await uploadGalleryImage(selectedId, file);
        setImages((prev) => [mapImage(row), ...prev]);
        ok += 1;
      } catch (err) {
        message.error(
          `${file.name}: ${err instanceof ApiError ? err.message : '上传失败'}`,
        );
      }
    }
    if (ok > 0) message.success(`已上传 ${ok} 张图片`);
  };

  const extractFromDoc = (file: File) => {
    if (!selectedId || isSystem) return;
    message.loading({ content: `正在从「${file.name}」抽取图片…`, key: 'extract' });
    window.setTimeout(() => {
      message.info({ content: '文档抽图尚未接入后端，请直接上传图片', key: 'extract' });
    }, 400);
  };

  const removeImage = (id: string) => {
    if (isSystem) {
      message.warning('系统图库图片不可删除');
      return;
    }
    Modal.confirm({
      title: '删除图片',
      content: '确认删除该图片？',
      okType: 'danger',
      onOk: async () => {
        try {
          await deleteGalleryImage(id);
          setImages((prev) => prev.filter((img) => img.id !== id));
          message.success('已删除');
        } catch (err) {
          message.error(err instanceof ApiError ? err.message : '删除失败');
        }
      },
    });
  };

  return (
    <div className="img-lib-page">
      <ImageLibrarySider
        loading={loading}
        galleries={galleries}
        selectedId={selectedId}
        onSelect={(id) => {
          setSelectedId(id);
          resetFilters();
        }}
        onOpenCreate={() => {
          form.resetFields();
          setCreateOpen(true);
        }}
        onOpenRename={(g) => {
          setSelectedId(g.id);
          renameForm.setFieldsValue({ name: g.name });
          setRenameOpen(true);
        }}
        onDelete={deleteGalleryHandler}
      />

      <main className="img-lib-main">
        {!selected ? (
          <div className="img-lib-intro">
            <h2 className="img-lib-intro-title">图片库・手动管理・写入章节</h2>
            <p className="img-lib-intro-desc">
              维护系统预置与个人图库素材，在写标页手动插入到章节正文；导出时按鉴权 URL 嵌图。
            </p>
            <div className="img-lib-intro-features">
              <div className="img-lib-feature">
                <div className="img-lib-feature-icon is-upload">
                  <PictureOutlined />
                </div>
                <div className="img-lib-feature-title">上传与整理素材</div>
                <div className="img-lib-feature-desc">
                  创建个人图库并上传 PNG / JPEG / WebP / GIF；系统图库只读可检索。暂不支持从历史方案自动抽图。
                </div>
              </div>
              <div className="img-lib-feature-bridge" />
              <div className="img-lib-feature">
                <div className="img-lib-feature-icon is-use">
                  <FolderOpenOutlined />
                </div>
                <div className="img-lib-feature-title">写作时手动插入</div>
                <div className="img-lib-feature-desc">
                  在章节编辑器中从图库选图插入 Markdown；不自动配图。被章节引用的图片删除前会提示占用位置。
                </div>
              </div>
            </div>
            <Button
              type="primary"
              size="large"
              icon={<PlusOutlined />}
              onClick={() => {
                form.resetFields();
                setCreateOpen(true);
              }}
            >
              新建图库
            </Button>
          </div>
        ) : (
          <div className="img-lib-detail">
            <div className="img-lib-detail-head">
              <div className="img-lib-detail-title">
                <FolderOpenOutlined />
                <span>{selected.name}</span>
                {isSystem ? <Tag>系统只读</Tag> : null}
              </div>
              {isSystem ? (
                <span className={styles.systemHint}>预置素材不可编辑，可检索后写入标书</span>
              ) : (
                <Button
                  icon={<EditOutlined />}
                  type={editMode ? 'primary' : 'default'}
                  onClick={() => setEditMode((v) => !v)}
                >
                  {editMode ? '完成编辑' : '编辑模式'}
                </Button>
              )}
            </div>

            <div className={styles.toolbar}>
              <Input.Search
                className={styles.toolbarSearch}
                allowClear
                placeholder="按名称检索，如 针入度"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                onSearch={(value) => {
                  setQuery(value.trim());
                  setPage(1);
                }}
              />
              <Select
                className={styles.toolbarSelect}
                allowClear
                placeholder="全部分类"
                options={categoryOptions}
                value={category}
                onChange={(value) => {
                  setCategory(value);
                  setPage(1);
                }}
              />
            </div>

            {isSystem ? null : (
              <div className="img-lib-upload-row">
                <Upload.Dragger
                  multiple
                  maxCount={5}
                  accept=".png,.jpg,.jpeg,.webp,.gif,image/png,image/jpeg,image/webp,image/gif"
                  showUploadList={false}
                  beforeUpload={(file, fileList) => {
                    if (file.size > 10 * 1024 * 1024) {
                      message.error(`${file.name} 超过 10MB`);
                      return Upload.LIST_IGNORE;
                    }
                    if (file === fileList[fileList.length - 1]) {
                      const valid = fileList
                        .filter((f) => f.size <= 10 * 1024 * 1024)
                        .slice(0, 5);
                      void addImages(valid);
                    }
                    return false;
                  }}
                  className="img-lib-upload-pane is-image"
                >
                  <p className="img-lib-upload-icon">
                    <UploadOutlined />
                  </p>
                  <p className="img-lib-upload-title">点击或拖拽上传图片</p>
                  <p className="img-lib-upload-hint">
                    单个文件大小不超过 10MB，支持 PNG、JPG、JPEG、WebP、GIF，每次上传 5 个
                  </p>
                </Upload.Dragger>

                <Upload.Dragger
                  accept=".doc,.docx"
                  maxCount={1}
                  showUploadList={false}
                  beforeUpload={(file) => {
                    if (file.size > 50 * 1024 * 1024) {
                      message.error('文件需 ≤50MB');
                      return Upload.LIST_IGNORE;
                    }
                    extractFromDoc(file);
                    return false;
                  }}
                  className="img-lib-upload-pane is-doc"
                >
                  <p className="img-lib-upload-icon">
                    <FileWordOutlined />
                  </p>
                  <p className="img-lib-upload-title">文档抽图</p>
                  <p className="img-lib-upload-hint">文件大小不超过 50MB，支持 docx、doc</p>
                </Upload.Dragger>
              </div>
            )}

            <Spin spinning={imagesLoading}>
              <div className="img-lib-grid-wrap">
                {images.length === 0 ? (
                  <div className="img-lib-empty">
                    <Empty
                      image={Empty.PRESENTED_IMAGE_SIMPLE}
                      description={
                        query || category
                          ? '无匹配图片'
                          : isSystem
                            ? '暂无系统预置图片'
                            : '暂无图片信息　点击上方上传'
                      }
                    />
                  </div>
                ) : (
                  <div className="img-lib-grid">
                    {pageImages.map((img) => (
                      <div key={img.id} className="img-lib-item">
                        <div className="img-lib-thumb">
                          {img.url ? (
                            <AuthImage src={img.url} alt={img.name} preview />
                          ) : (
                            <div className="img-lib-thumb-placeholder">
                              <PictureOutlined />
                            </div>
                          )}
                          {editMode && !isSystem ? (
                            <button
                              type="button"
                              className="img-lib-item-del"
                              onClick={() => removeImage(img.id)}
                              aria-label="删除"
                            >
                              <DeleteOutlined />
                            </button>
                          ) : null}
                        </div>
                        <div className="img-lib-item-name" title={img.name}>
                          {img.name}
                          {img.category ? (
                            <span className={styles.categoryTag}>{img.category}</span>
                          ) : null}
                        </div>
                        <div className="img-lib-item-meta">
                          {img.size} · {img.createdAt}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </Spin>

            <div className="img-lib-pager">
              <span>共 {images.length} 条</span>
              <Pagination
                size="small"
                current={page}
                pageSize={pageSize}
                total={images.length}
                showSizeChanger
                pageSizeOptions={['20', '40', '60']}
                onChange={(p, ps) => {
                  setPage(p);
                  setPageSize(ps);
                }}
              />
            </div>
          </div>
        )}
      </main>

      <ImageLibraryCreateModal
        open={createOpen}
        form={form}
        onCancel={() => setCreateOpen(false)}
        onOk={() => void createGalleryHandler()}
      />
      <ImageLibraryRenameModal
        open={renameOpen}
        form={renameForm}
        onCancel={() => setRenameOpen(false)}
        onOk={() => void renameGallery()}
      />
    </div>
  );
}
