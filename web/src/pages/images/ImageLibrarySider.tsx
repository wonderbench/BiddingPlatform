import { EllipsisOutlined, PlusOutlined } from '@ant-design/icons';
import { Button, Dropdown, Form, Input, Modal, Spin, Tag } from 'antd';
import type { FormInstance } from 'antd/es/form';
import type { ImageGallery } from './imageLibraryMappers';

type Props = {
  loading: boolean;
  galleries: ImageGallery[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onOpenCreate: () => void;
  onOpenRename: (gallery: ImageGallery) => void;
  onDelete: (id: string) => void;
};

/** 左侧图库列表（系统图库无重命名/删除菜单）。 */
export function ImageLibrarySider({
  loading,
  galleries,
  selectedId,
  onSelect,
  onOpenCreate,
  onOpenRename,
  onDelete,
}: Props) {
  return (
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
                onClick={() => onSelect(g.id)}
              >
                <div className="img-lib-card-top">
                  <div className="img-lib-card-name" title={g.name}>
                    {g.name}
                    {g.scope === 'system' ? (
                      <Tag style={{ marginLeft: 6 }}>系统</Tag>
                    ) : null}
                  </div>
                  {g.scope === 'system' ? null : (
                    <Dropdown
                      trigger={['click']}
                      menu={{
                        items: [
                          {
                            key: 'rename',
                            label: '重命名',
                            onClick: () => onOpenRename(g),
                          },
                          {
                            key: 'delete',
                            label: '删除',
                            danger: true,
                            onClick: () => onDelete(g.id),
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
                  )}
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
        <Button type="primary" block icon={<PlusOutlined />} onClick={onOpenCreate}>
          新建图库
        </Button>
      </div>
    </aside>
  );
}

export function ImageLibraryCreateModal({
  open,
  form,
  onCancel,
  onOk,
}: {
  open: boolean;
  form: FormInstance;
  onCancel: () => void;
  onOk: () => void;
}) {
  return (
    <Modal
      title="新建图库"
      open={open}
      onCancel={onCancel}
      onOk={onOk}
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
  );
}

export function ImageLibraryRenameModal({
  open,
  form,
  onCancel,
  onOk,
}: {
  open: boolean;
  form: FormInstance;
  onCancel: () => void;
  onOk: () => void;
}) {
  return (
    <Modal
      title="重命名图库"
      open={open}
      onCancel={onCancel}
      onOk={onOk}
      okText="保存"
      destroyOnHidden
    >
      <Form form={form} layout="vertical" style={{ marginTop: 8 }}>
        <Form.Item
          name="name"
          label="图库名称"
          rules={[{ required: true, message: '请输入图库名称' }]}
        >
          <Input maxLength={40} showCount />
        </Form.Item>
      </Form>
    </Modal>
  );
}
