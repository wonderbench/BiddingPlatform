import { EllipsisOutlined, PlusOutlined } from '@ant-design/icons';
import { Button, Dropdown, Empty, Spin, Tag } from 'antd';
import type { AuditProjectPublic } from '../../api/client';
import { STATUS_LABEL, formatCreatedAt, ownerAvatar } from './auditMeta';

type Props = {
  projects: AuditProjectPublic[];
  listLoading: boolean;
  selectedId: string | null;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  onCreate: () => void;
};

/** 质检页左栏：项目列表 + 新建入口。 */
export function AuditSider({
  projects,
  listLoading,
  selectedId,
  onSelect,
  onDelete,
  onCreate,
}: Props) {
  return (
    <aside className="audit-sider">
      <div className="audit-sider-head">我的项目</div>
      <div className="audit-sider-list">
        {listLoading ? (
          <div className="audit-sider-empty">
            <Spin />
          </div>
        ) : projects.length === 0 ? (
          <div className="audit-sider-empty">
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无项目，您可先新建项目" />
          </div>
        ) : (
          projects.map((p) => (
            <button
              key={p.id}
              type="button"
              className={`audit-card ${selectedId === p.id ? 'is-active' : ''}`}
              onClick={() => onSelect(p.id)}
            >
              <div className="audit-card-top">
                <div className="audit-card-name" title={p.name}>
                  {p.name}
                </div>
                <Dropdown
                  trigger={['click']}
                  menu={{
                    items: [
                      {
                        key: 'delete',
                        label: '删除',
                        danger: true,
                        onClick: () => onDelete(p.id),
                      },
                    ],
                  }}
                >
                  <span
                    className="audit-card-more"
                    onClick={(e) => e.stopPropagation()}
                    role="presentation"
                  >
                    <EllipsisOutlined />
                  </span>
                </Dropdown>
              </div>
              <div className="audit-card-meta">
                <span className="audit-avatar">{ownerAvatar(p.owner_nickname)}</span>
                <Tag color={STATUS_LABEL[p.status].color}>{STATUS_LABEL[p.status].text}</Tag>
              </div>
              <div className="audit-card-time">{formatCreatedAt(p.created_at)}</div>
            </button>
          ))
        )}
      </div>
      <div className="audit-sider-foot">
        <Button type="primary" block icon={<PlusOutlined />} onClick={onCreate}>
          新建项目
        </Button>
      </div>
    </aside>
  );
}
