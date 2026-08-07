import {
  DeleteOutlined,
  EditOutlined,
  EllipsisOutlined,
  FileWordOutlined,
  FolderOpenOutlined,
  PictureOutlined,
  PlusOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import {
  Button,
  Dropdown,
  Empty,
  Form,
  Input,
  Modal,
  Pagination,
  Spin,
  Upload,
  message,
} from 'antd';
import dayjs from 'dayjs';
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
  type GalleryImagePublic,
  type GalleryPublic,
} from '../../api/client';
import { AuthImage } from '../../components/AuthImage';

export interface ImageGallery {
  id: string;
  name: string;
  ownerName: string;
  createdAt: string;
}

export interface GalleryImage {
  id: string;
  galleryId: string;
  name: string;
  url: string;
  size: string;
  createdAt: string;
  status: 'ready' | 'parsing' | 'failed';
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function mapGallery(row: GalleryPublic): ImageGallery {
  const nick = row.owner_nickname?.trim() || '用';
  return {
    id: row.id,
    name: row.name,
    ownerName: nick.slice(0, 1),
    createdAt: dayjs(row.created_at).format('YYYY-MM-DD HH:mm:ss'),
  };
}

function mapImage(row: GalleryImagePublic): GalleryImage {
  return {
    id: row.id,
    galleryId: row.gallery_id,
    name: row.name,
    url: row.url,
    size: formatSize(row.size),
    createdAt: dayjs(row.created_at).format('YYYY-MM-DD HH:mm:ss'),
    status: row.status === 'failed' ? 'failed' : 'ready',
  };
}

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
  const [form] = Form.useForm();
  const [renameForm] = Form.useForm();

  const loadGalleries = useCallback(async () => {
    setLoading(true);
    try {
      const rows = await listGalleries();
      setGalleries(rows.map(mapGallery));
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '加载图库失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadGalleries();
  }, [loadGalleries]);

  const loadImages = useCallback(async (galleryId: string) => {
    setImagesLoading(true);
    try {
      const rows = await listGalleryImages(galleryId);
      setImages(rows.map(mapImage));
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '加载图片失败');
      setImages([]);
    } finally {
      setImagesLoading(false);
    }
  }, []);

  useEffect(() => {
    if (selectedId) {
      void loadImages(selectedId);
    } else {
      setImages([]);
    }
  }, [selectedId, loadImages]);

  const selected = galleries.find((g) => g.id === selectedId) ?? null;
  const galleryImages = useMemo(
    () => images.filter((img) => img.galleryId === selectedId),
    [images, selectedId],
  );
  const pageImages = galleryImages.slice((page - 1) * pageSize, page * pageSize);

  const openCreate = () => {
    form.resetFields();
    setCreateOpen(true);
  };

  const createGalleryHandler = async () => {
    const values = await form.validateFields();
    try {
      const row = await createGallery({ name: values.name.trim() });
      const item = mapGallery(row);
      setGalleries((prev) => [item, ...prev]);
      setSelectedId(item.id);
      setCreateOpen(false);
      setEditMode(false);
      setPage(1);
      message.success('图库已创建');
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '创建失败');
    }
  };

  const renameGallery = async () => {
    if (!selected) return;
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
    if (!selectedId) return;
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
    if (ok > 0) {
      message.success(`已上传 ${ok} 张图片`);
    }
  };

  const extractFromDoc = (file: File) => {
    if (!selectedId) return;
    message.loading({ content: `正在从「${file.name}」抽取图片…`, key: 'extract' });
    window.setTimeout(() => {
      message.info({ content: '文档抽图尚未接入后端，请直接上传图片', key: 'extract' });
    }, 400);
  };

  const removeImage = (id: string) => {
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
      <aside className="img-lib-sider">
        <div className="img-lib-sider-head">
          <span>我的图库</span>
        </div>
        <Spin spinning={loading}>
          <div className="img-lib-sider-list">
            {galleries.length === 0 ? (
              <div className="img-lib-sider-empty">暂无图库</div>
            ) : (
              galleries.map((g) => (
                <button
                  key={g.id}
                  type="button"
                  className={`img-lib-card ${selectedId === g.id ? 'is-active' : ''}`}
                  onClick={() => {
                    setSelectedId(g.id);
                    setEditMode(false);
                    setPage(1);
                  }}
                >
                  <div className="img-lib-card-top">
                    <div className="img-lib-card-name" title={g.name}>
                      {g.name}
                    </div>
                    <Dropdown
                      trigger={['click']}
                      menu={{
                        items: [
                          {
                            key: 'rename',
                            label: '重命名',
                            onClick: () => {
                              setSelectedId(g.id);
                              renameForm.setFieldsValue({ name: g.name });
                              setRenameOpen(true);
                            },
                          },
                          {
                            key: 'delete',
                            label: '删除',
                            danger: true,
                            onClick: () => deleteGalleryHandler(g.id),
                          },
                        ],
                      }}
                    >
                      <span
                        className="img-lib-card-more"
                        onClick={(e) => e.stopPropagation()}
                        role="presentation"
                      >
                        <EllipsisOutlined />
                      </span>
                    </Dropdown>
                  </div>
                  <div className="img-lib-card-meta">
                    <span className="img-lib-avatar">{g.ownerName}</span>
                    <span>{g.createdAt}</span>
                  </div>
                </button>
              ))
            )}
            {galleries.length > 0 ? (
              <div className="img-lib-sider-end">——没有更多图库了——</div>
            ) : null}
          </div>
        </Spin>
        <div className="img-lib-sider-foot">
          <Button type="primary" block icon={<PlusOutlined />} onClick={openCreate}>
            新建图库
          </Button>
        </div>
      </aside>

      <main className="img-lib-main">
        {!selected ? (
          <div className="img-lib-intro">
            <h2 className="img-lib-intro-title">专属图片库・AI 智能解析・标书一键引用</h2>
            <p className="img-lib-intro-desc">
              上传专属优质图片至个人图库中，AI 将自动解析图片内容，在 AI 标书生成时可直接选用引用。
            </p>
            <div className="img-lib-intro-features">
              <div className="img-lib-feature">
                <div className="img-lib-feature-icon is-upload">
                  <PictureOutlined />
                </div>
                <div className="img-lib-feature-title">智能抽取方案图片</div>
                <div className="img-lib-feature-desc">
                  提前在图片库上传素材，支持直接上传图片，或上传历史技术方案，系统将自动从中抽取图片。
                </div>
              </div>
              <div className="img-lib-feature-bridge" />
              <div className="img-lib-feature">
                <div className="img-lib-feature-icon is-use">
                  <FolderOpenOutlined />
                </div>
                <div className="img-lib-feature-title">标书配图智能调用</div>
                <div className="img-lib-feature-desc">
                  生成标书时，在图片设置里开启个人图库，系统将自动引用库中适配的图片。
                </div>
              </div>
            </div>
            <Button type="primary" size="large" icon={<PlusOutlined />} onClick={openCreate}>
              新建图库
            </Button>
          </div>
        ) : (
          <div className="img-lib-detail">
            <div className="img-lib-detail-head">
              <div className="img-lib-detail-title">
                <FolderOpenOutlined />
                <span>{selected.name}</span>
              </div>
              <Button
                icon={<EditOutlined />}
                type={editMode ? 'primary' : 'default'}
                onClick={() => setEditMode((v) => !v)}
              >
                {editMode ? '完成编辑' : '编辑模式'}
              </Button>
            </div>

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

            <Spin spinning={imagesLoading}>
              <div className="img-lib-grid-wrap">
                {galleryImages.length === 0 ? (
                  <div className="img-lib-empty">
                    <Empty
                      image={Empty.PRESENTED_IMAGE_SIMPLE}
                      description="暂无图片信息　点击上方上传"
                    />
                  </div>
                ) : (
                  <div className="img-lib-grid">
                    {pageImages.map((img) => (
                      <div key={img.id} className="img-lib-item">
                        <div className="img-lib-thumb">
                          {img.url ? (
                            <AuthImage src={img.url} alt={img.name} />
                          ) : (
                            <div className="img-lib-thumb-placeholder">
                              <PictureOutlined />
                            </div>
                          )}
                          {editMode ? (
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
              <span>共 {galleryImages.length} 条</span>
              <Pagination
                size="small"
                current={page}
                pageSize={pageSize}
                total={galleryImages.length}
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

      <Modal
        title="新建图库"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onOk={() => void createGalleryHandler()}
        okText="创建"
        destroyOnHidden
      >
        <Form form={form} layout="vertical" style={{ marginTop: 8 }}>
          <Form.Item
            name="name"
            label="图库名称"
            rules={[
              { required: true, message: '请输入图库名称' },
              { max: 40, message: '不超过 40 字' },
            ]}
          >
            <Input placeholder="例如：市政养护素材" maxLength={40} showCount />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="重命名图库"
        open={renameOpen}
        onCancel={() => setRenameOpen(false)}
        onOk={() => void renameGallery()}
        okText="保存"
        destroyOnHidden
      >
        <Form form={renameForm} layout="vertical" style={{ marginTop: 8 }}>
          <Form.Item
            name="name"
            label="图库名称"
            rules={[{ required: true, message: '请输入图库名称' }]}
          >
            <Input maxLength={40} showCount />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
