import {
  InfoCircleOutlined,
  MoreOutlined,
  SettingOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { Button, Dropdown, Tag, Tooltip, Tree } from 'antd';
import type { DataNode, TreeProps } from 'antd/es/tree';
import type { Key } from 'react';
import type { ChapterPublic, OutlineNodePublic } from '../../../api/client';
import { ChapterStatusDot } from '../../../components/StatusTag';
import { countContentChars } from '../../../utils/outlineTreeOps';
import styles from './WritePage.module.css';

export type WriteTreeHandlers = {
  /** 打开正文编辑分栏（叶标题 / 操作→编辑正文） */
  onOpenLeaf: (nodeId: string) => void;
  /** 打开段落设置弹窗（设置按钮） */
  onOpenSettings: (nodeId: string) => void;
  onGenerateLeaf: (nodeId: string) => void;
  onBatchBranch: (nodeId: string) => void;
  onAddSibling: (nodeId: string) => void;
  onAddChild: (nodeId: string) => void;
  onMoveUp: (nodeId: string) => void;
  onMoveDown: (nodeId: string) => void;
  onDeleteNode: (nodeId: string) => void;
  writing: boolean;
};

function structureMenuItems(handlers: WriteTreeHandlers, nodeId: string) {
  return [
    { type: 'divider' as const },
    {
      key: 'addSibling',
      label: '新增同级',
      disabled: handlers.writing,
      onClick: () => handlers.onAddSibling(nodeId),
    },
    {
      key: 'addChild',
      label: '新增子级',
      disabled: handlers.writing,
      onClick: () => handlers.onAddChild(nodeId),
    },
    {
      key: 'moveUp',
      label: '上移',
      disabled: handlers.writing,
      onClick: () => handlers.onMoveUp(nodeId),
    },
    {
      key: 'moveDown',
      label: '下移',
      disabled: handlers.writing,
      onClick: () => handlers.onMoveDown(nodeId),
    },
    {
      key: 'delete',
      label: '删除',
      disabled: handlers.writing,
      danger: true,
      onClick: () => handlers.onDeleteNode(nodeId),
    },
  ];
}

function uiStatus(status: ChapterPublic['status'] | undefined) {
  const map = {
    empty: 'empty',
    generating: 'writing',
    draft: 'editing',
    done: 'done',
    failed: 'failed',
  } as const;
  return map[status as keyof typeof map] ?? 'empty';
}

function wordCountClass(status: ChapterPublic['status'] | undefined): string {
  if (status === 'generating') return `${styles.wordCount} ${styles.isWriting}`;
  if (status === 'failed') return `${styles.wordCount} ${styles.isFailed}`;
  if (status === 'done' || status === 'draft') return `${styles.wordCount} ${styles.isDone}`;
  return styles.wordCount;
}

function mapWriteTree(
  nodes: OutlineNodePublic[],
  chapterByNode: Map<string, ChapterPublic>,
  handlers: WriteTreeHandlers,
  activeNodeId: string | null,
): DataNode[] {
  return nodes.map((node) => {
    const isLeaf = !node.children?.length;
    const chapter = chapterByNode.get(node.id);
    const actual =
      typeof chapter?.content_chars === 'number' && chapter.content_chars > 0
        ? chapter.content_chars
        : countContentChars(chapter?.content_md);
    const target = node.target_words || 0;
    const basis = (node.word_length_basis || '').trim();
    const isActive = Boolean(activeNodeId && node.id === activeNodeId);

    const title = (
      <div className={styles.row}>
        {isLeaf ? <ChapterStatusDot status={uiStatus(chapter?.status)} /> : null}
        <button
          type="button"
          className={isActive ? `${styles.rowTitle} ${styles.isActive}` : styles.rowTitle}
          disabled={!isLeaf}
          onClick={() => {
            if (isLeaf) handlers.onOpenLeaf(node.id);
          }}
          title={node.title}
        >
          {node.title}
        </button>
        {isLeaf && chapter?.locked_from_proposal ? (
          <Tag color="blue" style={{ marginInlineEnd: 0 }}>
            原文
          </Tag>
        ) : null}
        {isLeaf && chapter?.editing_by ? (
          <Tag color="orange" style={{ marginInlineEnd: 0 }}>
            {chapter.editing_by.username} 编辑中
          </Tag>
        ) : null}
        <div className={styles.rowMeta}>
          {isLeaf ? (
            <>
              <span className={wordCountClass(chapter?.status)}>
                {actual} / {target}
              </span>
              <Tooltip title={basis || '目标字数由篇幅设置或智能分配决定'}>
                <InfoCircleOutlined style={{ color: 'var(--color-text-secondary)' }} />
              </Tooltip>
            </>
          ) : null}
          <div className={styles.rowActions}>
            <Tooltip title="段落设置">
              <Button
                type="text"
                size="small"
                icon={<SettingOutlined />}
                disabled={handlers.writing}
                onClick={() => handlers.onOpenSettings(node.id)}
              >
                设置
              </Button>
            </Tooltip>
            <Dropdown
              menu={{
                items: isLeaf
                  ? [
                      {
                        key: 'edit',
                        label: '编辑正文',
                        onClick: () => handlers.onOpenLeaf(node.id),
                      },
                      {
                        key: 'gen',
                        label: actual > 0 ? '重编本段' : '生成本段',
                        disabled: handlers.writing,
                        onClick: () => handlers.onGenerateLeaf(node.id),
                      },
                      ...structureMenuItems(handlers, node.id),
                    ]
                  : [
                      {
                        key: 'batch',
                        label: '批量生成本枝',
                        disabled: handlers.writing,
                        onClick: () => handlers.onBatchBranch(node.id),
                      },
                      ...structureMenuItems(handlers, node.id),
                    ],
              }}
            >
              <Button type="text" size="small" icon={<MoreOutlined />} disabled={handlers.writing}>
                操作
              </Button>
            </Dropdown>
            {isLeaf ? (
              <Button
                size="small"
                icon={<ThunderboltOutlined />}
                disabled={handlers.writing || chapter?.status === 'generating'}
                onClick={() => handlers.onGenerateLeaf(node.id)}
              >
                {actual > 0 ? '继续生成' : '生成本段'}
              </Button>
            ) : (
              <Button
                size="small"
                type="primary"
                ghost
                icon={<ThunderboltOutlined />}
                disabled={handlers.writing}
                onClick={() => handlers.onBatchBranch(node.id)}
              >
                批量生成
              </Button>
            )}
          </div>
        </div>
      </div>
    );

    return {
      key: node.id,
      title,
      children: node.children?.length
        ? mapWriteTree(node.children, chapterByNode, handlers, activeNodeId)
        : undefined,
      isLeaf,
    };
  });
}

export function WriteBodyTree({
  tree,
  chapterByNode,
  expandedKeys,
  onExpand,
  handlers,
  activeNodeId = null,
}: {
  tree: OutlineNodePublic[];
  chapterByNode: Map<string, ChapterPublic>;
  expandedKeys: Key[];
  onExpand: TreeProps['onExpand'];
  handlers: WriteTreeHandlers;
  activeNodeId?: string | null;
}) {
  if (!tree.length) {
    return <div className={styles.hint}>暂无目录节点，请回「生成方案目录」完成确认</div>;
  }

  const treeData = mapWriteTree(tree, chapterByNode, handlers, activeNodeId);

  return (
    <Tree
      blockNode
      selectable={false}
      treeData={treeData}
      expandedKeys={expandedKeys}
      onExpand={onExpand}
    />
  );
}
