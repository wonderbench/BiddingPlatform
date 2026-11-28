import { CopyOutlined, DeleteOutlined, DownOutlined } from '@ant-design/icons';
import { Button, Dropdown, Space, Tree } from 'antd';
import type { DataNode, TreeProps } from 'antd/es/tree';
import type { Key, RefObject } from 'react';
import { WritingDownloadMenu } from '../../../components/WritingDownloadMenu';
import { DEFAULT_SEGMENT_WORDS, PAGE_WORDS, type WordLengthMode } from '../../../components/LengthPresetModal';
import type { OutlineGenPhase } from '../outlineJobAttach';

type Props = {
  projectId: string;
  generating: boolean;
  genPhase: OutlineGenPhase;
  hasTree: boolean;
  nodeCount: number;
  leafCount: number;
  wordLengthMode: WordLengthMode;
  segmentWords: number;
  allNodeKeys: string[];
  keysToShowLevel: (maxVisibleLevel: number) => string[];
  expandedKeys: Key[];
  onExpandedKeysChange: (keys: Key[]) => void;
  treeData: DataNode[];
  treeWrapRef: RefObject<HTMLDivElement | null>;
  treeDragging: boolean;
  onTreeDragStart: NonNullable<TreeProps['onDragStart']>;
  onTreeDragEnd: NonNullable<TreeProps['onDragEnd']>;
  onTreeDrop: NonNullable<TreeProps['onDrop']>;
  onCopyOutline: () => void;
  onClearOutline: () => void;
};

/** 右栏：预览目录工具条（层级/复制/下载/删除）、统计与可拖拽目录树 */
export function OutlinePreviewPanel(p: Props) {
  const { generating, hasTree, wordLengthMode, segmentWords, leafCount } = p;
  const estWords = leafCount * (wordLengthMode === 'smart' ? DEFAULT_SEGMENT_WORDS : segmentWords);
  const estPages = leafCount === 0 ? 0 : Math.ceil(estWords / PAGE_WORDS);
  const segmentHint = wordLengthMode === 'smart' ? '智能分配' : `单段 ${segmentWords} 字`;
  return (
    <div className="wc-doc-panel outline-preview-panel">
      <div className="outline-preview-toolbar">
        <div className="outline-preview-toolbar-actions">
          <strong className="outline-preview-title">预览目录</strong>
          <Space size={8} className="outline-preview-toolbar-btns">
            <Dropdown
              menu={{
                items: [
                  {
                    key: 'expand-all',
                    label: '展示全部',
                    disabled: !hasTree,
                    onClick: () => p.onExpandedKeysChange(p.allNodeKeys),
                  },
                  {
                    key: 'collapse-all',
                    label: '折叠全部',
                    disabled: !hasTree,
                    onClick: () => p.onExpandedKeysChange([]),
                  },
                  {
                    key: 'show-l2',
                    label: '展示二级',
                    disabled: !hasTree,
                    onClick: () => p.onExpandedKeysChange(p.keysToShowLevel(2)),
                  },
                  {
                    key: 'show-l3',
                    label: '展示三级',
                    disabled: !hasTree,
                    onClick: () => p.onExpandedKeysChange(p.keysToShowLevel(3)),
                  },
                ],
              }}
            >
              <Button size="small" disabled={generating || !hasTree}>
                层级操作 <DownOutlined />
              </Button>
            </Dropdown>
            <Button
              size="small"
              icon={<CopyOutlined />}
              disabled={generating || !hasTree}
              onClick={p.onCopyOutline}
            >
              复制目录
            </Button>
            <WritingDownloadMenu projectId={p.projectId} disabled={generating || !hasTree} />
            <Button
              size="small"
              danger
              icon={<DeleteOutlined />}
              disabled={generating || !hasTree}
              onClick={p.onClearOutline}
            >
              删除目录
            </Button>
          </Space>
        </div>
        <div className="outline-preview-stats">
          <div className="outline-stat-row">
            <span className="outline-stat-item outline-stat-item--left">
              <span className="outline-stat-label">全部节点</span>
              <span className="outline-stat-value">{p.nodeCount}</span>
              <span className="outline-stat-unit">个</span>
            </span>
            <span className="outline-stat-divider" aria-hidden />
            <span className="outline-stat-item outline-stat-item--right">
              <span className="outline-stat-label">预估字数</span>
              <span className="outline-stat-value">{estWords.toLocaleString()}</span>
              <span className="outline-stat-hint">（{segmentHint}）</span>
            </span>
          </div>
          <div className="outline-stat-row">
            <span className="outline-stat-item outline-stat-item--left">
              <span className="outline-stat-label">正文节点</span>
              <span className="outline-stat-value">{leafCount}</span>
              <span className="outline-stat-unit">个</span>
            </span>
            <span className="outline-stat-divider" aria-hidden />
            <span className="outline-stat-item outline-stat-item--right">
              <span className="outline-stat-label">预估页数</span>
              <span className="outline-stat-value">{estPages}</span>
              <span className="outline-stat-hint">（每页 {PAGE_WORDS} 字）</span>
            </span>
          </div>
        </div>
      </div>
      <div
        ref={p.treeWrapRef}
        className={`outline-tree-wrap${p.treeDragging ? ' is-dragging' : ''}`}
      >
        {hasTree ? (
          <Tree
            blockNode
            selectable={false}
            draggable={generating ? false : { icon: false, nodeDraggable: () => true }}
            treeData={p.treeData}
            expandedKeys={p.expandedKeys}
            onExpand={(keys) => p.onExpandedKeysChange(keys)}
            onDragStart={p.onTreeDragStart}
            onDragEnd={p.onTreeDragEnd}
            onDrop={p.onTreeDrop}
          />
        ) : (
          <span className="meta">
            {p.genPhase === 'tree'
              ? '未发布目录预览生成中…'
              : generating
                ? '等待目录预览…'
                : '暂无目录节点'}
          </span>
        )}
      </div>
    </div>
  );
}
