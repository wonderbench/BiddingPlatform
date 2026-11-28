import {
  DeleteOutlined,
  HolderOutlined,
  StarOutlined,
  SubnodeOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons';
import { Button, Dropdown, Input, Tooltip } from 'antd';
import type { DataNode } from 'antd/es/tree';
import type { ReactNode } from 'react';

type MapTreeEditableOpts = {
  nodes: DataNode[];
  editId: string | null;
  editTitle: string;
  plainTitle: (key: string) => string;
  setEditId: (id: string | null) => void;
  setEditTitle: (t: string) => void;
  onCommit: (id: string, title: string) => void;
  onOpenExpand: (id: string, mode: 'add_child' | 'add_sibling') => void;
  onQuickAddChild: (id: string) => void;
  onOpenOptimize: (id: string) => void;
  onOpenDiff: (id: string) => void;
  onRemove: (id: string) => void;
  nodeLevel: (id: string) => number;
  actionsDisabled: boolean;
};

export function mapTreeEditable(opts: MapTreeEditableOpts): DataNode[] {
  const {
    nodes,
    editId,
    editTitle,
    plainTitle,
    setEditId,
    setEditTitle,
    onCommit,
    onOpenExpand,
    onQuickAddChild,
    onOpenOptimize,
    onOpenDiff,
    onRemove,
    nodeLevel,
    actionsDisabled,
  } = opts;
  return nodes.map((node) => {
    const key = String(node.key);
    const level = nodeLevel(key);
    const canAddChild = level < 6;
    const titleCell =
      editId === node.key ? (
        <Input
          size="small"
          value={editTitle}
          autoFocus
          onChange={(e) => setEditTitle(e.target.value)}
          onBlur={() => {
            const fallback = plainTitle(key);
            if (editId) onCommit(editId, editTitle.trim() || fallback);
            setEditId(null);
          }}
          onPressEnter={() => {
            const fallback = plainTitle(key);
            if (editId) onCommit(editId, editTitle.trim() || fallback);
            setEditId(null);
          }}
        />
      ) : (
        <span
          className="outline-row-title"
          role="button"
          tabIndex={0}
          onDoubleClick={() => {
            setEditId(key);
            setEditTitle(plainTitle(key));
          }}
        >
          {node.title as ReactNode}
        </span>
      );

    return {
      ...node,
      title: (
        <span className="outline-row">
          {titleCell}
          {editId === node.key ? null : (
            <span className="outline-row-actions">
              <Dropdown
                disabled={actionsDisabled}
                menu={{
                  items: [
                    {
                      key: 'sibling',
                      label: '增加同级节点',
                      onClick: () => onOpenExpand(key, 'add_sibling'),
                    },
                    {
                      key: 'child',
                      label: '增加子节点',
                      disabled: !canAddChild,
                      onClick: () => onOpenExpand(key, 'add_child'),
                    },
                    { type: 'divider' },
                    {
                      key: 'blank',
                      label: '快速添加空白子节点',
                      disabled: !canAddChild,
                      onClick: () => onQuickAddChild(key),
                    },
                  ],
                }}
              >
                <Tooltip title="增加节点">
                  <Button
                    size="small"
                    className="outline-row-action-btn outline-row-action-btn--labeled"
                    icon={<SubnodeOutlined />}
                    disabled={actionsDisabled}
                    onClick={(e) => e.stopPropagation()}
                  >
                    <span className="outline-row-action-label">增加节点</span>
                  </Button>
                </Tooltip>
              </Dropdown>
              <Tooltip title="目录优化">
                <Button
                  size="small"
                  className="outline-row-action-btn outline-row-action-btn--labeled"
                  icon={<UnorderedListOutlined />}
                  disabled={actionsDisabled}
                  onClick={(e) => {
                    e.stopPropagation();
                    onOpenOptimize(key);
                  }}
                >
                  <span className="outline-row-action-label">目录优化</span>
                </Button>
              </Tooltip>
              <Tooltip title="差异化">
                <Button
                  size="small"
                  className="outline-row-action-btn outline-row-action-btn--labeled"
                  icon={<StarOutlined />}
                  disabled={actionsDisabled}
                  onClick={(e) => {
                    e.stopPropagation();
                    onOpenDiff(key);
                  }}
                >
                  <span className="outline-row-action-label">差异化</span>
                </Button>
              </Tooltip>
              <Tooltip title="删除">
                <Button
                  size="small"
                  className="outline-row-action-btn outline-row-action-btn--icon"
                  danger
                  icon={<DeleteOutlined />}
                  disabled={actionsDisabled}
                  onClick={(e) => {
                    e.stopPropagation();
                    onRemove(key);
                  }}
                />
              </Tooltip>
              <span
                className={`outline-drag-handle${actionsDisabled ? ' is-disabled' : ''}`}
                title={actionsDisabled ? '生成中不可拖拽' : '拖拽排序'}
                aria-label="拖拽排序"
                onClick={(e) => e.stopPropagation()}
                onMouseDown={(e) => e.stopPropagation()}
              >
                <HolderOutlined />
              </span>
            </span>
          )}
        </span>
      ),
      children: node.children
        ? mapTreeEditable({ ...opts, nodes: node.children })
        : undefined,
    };
  });
}
