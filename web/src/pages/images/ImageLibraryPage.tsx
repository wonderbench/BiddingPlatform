import {
  EditOutlined,
  FolderOpenOutlined,
  PictureOutlined,
  PlusOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import {
  Alert,
  App,
  Button,
  Empty,
  Form,
  Pagination,
  Spin,
  Tag,
  Upload,
} from 'antd';
import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  createGallery,
  deleteGallery,
  deleteGalleryImage,
  listGalleries,
  updateGallery,
  uploadGalleryImage,
} from '../../api/client';
import styles from './ImageLibraryPage.module.css';
import meta from './ImageLibraryMeta.module.css';
import {
  mapGallery,
  type GalleryImage,
  type ImageGallery,
} from './imageLibraryMappers';
import { hasActiveFilters } from './imageLibraryQuery';
import { ImageBatchTagModal } from './ImageBatchTagModal';
import { ImageLibraryCard } from './ImageLibraryCard';
import { ImageLibraryToolbar } from './ImageLibraryToolbar';
import { ImageMetaDrawer } from './ImageMetaDrawer';
import {
  ImageLibraryCreateModal,
  ImageLibraryRenameModal,
  ImageLibrarySider,
} from './ImageLibrarySider';
import { useImageLibraryImages } from './useImageLibraryImages';

export function GalleryLibraryPanel() {
  const { message, modal } = App.useApp();
  const [loading, setLoading] = useState(true);
  const [galleries, setGalleries] = useState<ImageGallery[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [editMode, setEditMode] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [renameOpen, setRenameOpen] = useState(false);
  const [detail, setDetail] = useState<GalleryImage | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [batchIds, setBatchIds] = useState<string[]>([]);
  const [form] = Form.useForm();
  const [renameForm] = Form.useForm();

  // 仅挂载时调用一次，loading 初值已为 true，无需同步置位
  const loadGalleries = useCallback(async () => {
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
  }, [message]);

  useEffect(() => {
    // 经微任务调度，保证 setState 发生在异步回调而非 effect 同步段
    void Promise.resolve().then(loadGalleries);
  }, [loadGalleries]);

  const selected = galleries.find((g) => g.id === selectedId) ?? null;
  const isSystem = selected?.scope === 'system';
  const lib = useImageLibraryImages(selectedId);
  const categories = [...new Set(lib.items.flatMap((i) => (i.category ? [i.category] : [])))];

  const resetFilters = () => {
    lib.reset();
    setSelectedIds([]);
    setEditMode(false);
  };

  const createGalleryHandler = async () => {
    const values = await form.validateFields().catch(() => null);
    if (!values) return;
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
    const values = await renameForm.validateFields().catch(() => null);
    if (!values) return;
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
    modal.confirm({
      title: '删除图库',
      content: '删除后图库内图片将一并移除，是否继续？',
      okType: 'danger',
      onOk: async () => {
        try {
          await deleteGallery(id);
          setGalleries((prev) => prev.filter((g) => g.id !== id));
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
        await uploadGalleryImage(selectedId, file);
        ok += 1;
      } catch (err) {
        message.error(
          `${file.name}: ${err instanceof ApiError ? err.message : '上传失败'}`,
        );
      }
    }
    if (ok > 0) {
      lib.reload();
      message.success(`已上传 ${ok} 张图片`);
    }
  };

  const removeImage = (id: string) => {
    if (isSystem) {
      message.warning('系统图库图片不可删除');
      return;
    }
    modal.confirm({
      title: '删除图片',
      content: '确认删除该图片？',
      okType: 'danger',
      onOk: async () => {
        try {
          await deleteGalleryImage(id);
          lib.reload();
          message.success('已删除');
        } catch (err) {
          message.error(err instanceof ApiError ? err.message : '删除失败');
          // 被章节引用时直接打开使用位置，便于逐处移除
          if (err instanceof ApiError && err.code === 40987) {
            setDetail(lib.items.find((img) => img.id === id) ?? null);
          }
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

            <ImageLibraryToolbar
              filters={lib.filters}
              onChange={lib.setFilters}
              refreshKey={lib.items}
            />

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
              </div>
            )}

            {editMode && !isSystem ? (
              <div className={meta.batchBar}>
                <span>已选 {selectedIds.length} 张</span>
                <Button
                  size="small"
                  disabled={selectedIds.length === 0}
                  onClick={() => setBatchIds(selectedIds)}
                >
                  批量编辑标签
                </Button>
              </div>
            ) : null}

            <Spin spinning={lib.loading}>
              <div className="img-lib-grid-wrap">
                {lib.error ? (
                  <div className={meta.stateBox}>
                    <Alert type="error" showIcon message={lib.error} />
                    <Button onClick={lib.reload}>重试</Button>
                  </div>
                ) : lib.items.length === 0 ? (
                  <div className="img-lib-empty">
                    <Empty
                      image={Empty.PRESENTED_IMAGE_SIMPLE}
                      description={
                        hasActiveFilters(lib.filters)
                          ? '无匹配图片'
                          : isSystem
                            ? '暂无系统预置图片'
                            : '暂无图片信息　点击上方上传'
                      }
                    />
                  </div>
                ) : (
                  <div className="img-lib-grid">
                    {lib.items.map((img) => (
                      <ImageLibraryCard
                        key={img.id}
                        image={img}
                        selectable={editMode && !isSystem}
                        selected={selectedIds.includes(img.id)}
                        showDelete={editMode && !isSystem}
                        onToggleSelect={() =>
                          setSelectedIds((prev) =>
                            prev.includes(img.id)
                              ? prev.filter((id) => id !== img.id)
                              : [...prev, img.id],
                          )
                        }
                        onOpenDetail={() => setDetail(img)}
                        onDelete={() => removeImage(img.id)}
                      />
                    ))}
                  </div>
                )}
              </div>
            </Spin>

            <div className="img-lib-pager">
              <span>共 {lib.total} 条</span>
              <Pagination
                size="small"
                current={lib.page}
                pageSize={lib.pageSize}
                total={lib.total}
                showSizeChanger
                pageSizeOptions={['20', '40', '60']}
                onChange={lib.changePage}
              />
            </div>
          </div>
        )}
      </main>

      <ImageMetaDrawer
        image={detail}
        readOnly={isSystem}
        categories={categories}
        onClose={() => setDetail(null)}
        onSaved={() => {
          setDetail(null);
          lib.reload();
        }}
      />
      <ImageBatchTagModal
        imageIds={batchIds}
        onClose={() => setBatchIds([])}
        onDone={() => {
          setBatchIds([]);
          setSelectedIds([]);
          lib.reload();
        }}
      />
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
