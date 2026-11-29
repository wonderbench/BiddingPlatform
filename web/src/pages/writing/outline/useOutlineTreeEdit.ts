import { App } from 'antd';
import type { DataNode, TreeProps } from 'antd/es/tree';
import { useCallback, useEffect, useMemo, useRef, useState, type Key } from 'react';
import type { OutlineAiEditMode } from '../../../components/OutlineAiEditModal';
import { flattenOutlineNodes, type OutlineAiPreviewNode } from '../../../api/client';
import {
  addChildNode,
  appendChildren,
  assignIdsToPreview,
  collectAncestorKeys,
  countLeaves,
  findOutlineNode,
  formatOutlineText,
  insertSiblingsAfter,
  moveOutlineNode,
  nodeHasDescendants,
  removeNode,
  replaceChildren,
  replaceNodeSubtree,
  type OutlineDropPosition,
} from '../../../utils/outlineTreeOps';
import { mapTreeEditable } from './mapTreeEditable';
import { toTreeData, updateTitleInTree } from './outlineDisplay';
import type { OutlineData } from './useOutlineData';
import type { OutlineGeneration } from './useOutlineGeneration';

/**
 * 预览目录的本地编辑：行内改名、增删节点、拖拽排序、AI 局部编辑应用、展开折叠。
 * 所有改动只落本地 tree，保存由 useOutlineSave 负责。
 */
export function useOutlineTreeEdit(data: OutlineData, gen: OutlineGeneration) {
  const { message, modal } = App.useApp();
  const { tree, setTree, setEmpty } = data;
  const { displayTree, generating, setPreviewTree, setPreviewUnpublished } = gen;
  const [editId, setEditId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [aiEditOpen, setAiEditOpen] = useState(false);
  const [aiEditMode, setAiEditMode] = useState<OutlineAiEditMode>('add_child');
  const [aiEditNodeId, setAiEditNodeId] = useState<string | null>(null);
  /** 预览树展开键（层级操作） */
  const [expandedKeys, setExpandedKeys] = useState<Key[]>([]);
  const treeWrapRef = useRef<HTMLDivElement | null>(null);
  const [treeDragging, setTreeDragging] = useState(false);
  /** dragstart 的 target 是整行 treenode，需用 mousedown 记录是否从手柄发起 */
  const dragFromHandleRef = useRef(false);

  const plainTitleById = useMemo(() => {
    const m = new Map<string, string>();
    for (const n of flattenOutlineNodes(displayTree)) m.set(n.id, n.title);
    return m;
  }, [displayTree]);

  const levelById = useMemo(() => {
    const m = new Map<string, number>();
    for (const n of flattenOutlineNodes(displayTree)) m.set(n.id, n.level);
    return m;
  }, [displayTree]);

  const onAddChild = useCallback((parentId: string) => {
    setTree((prev) => addChildNode(prev, parentId));
    setEmpty(false);
    setExpandedKeys((prev) => (prev.includes(parentId) ? prev : [...prev, parentId]));
  }, [setTree, setEmpty]);

  const openAiEdit = useCallback((mode: OutlineAiEditMode, nodeId: string | null) => {
    setAiEditMode(mode);
    setAiEditNodeId(nodeId);
    setAiEditOpen(true);
  }, []);

  const aiSourceNode = useMemo(() => {
    if (!aiEditNodeId) return null;
    return findOutlineNode(tree, aiEditNodeId);
  }, [tree, aiEditNodeId]);

  const onAiApply = useCallback(
    (preview: OutlineAiPreviewNode[], mode: OutlineAiEditMode, nodeId: string | null) => {
      if (mode === 'diff' && !nodeId) {
        const next = assignIdsToPreview(preview, null, 1);
        setTree(next);
        setEmpty(next.length === 0);
        setExpandedKeys(next.map((n) => n.id));
        setAiEditOpen(false);
        message.success('已应用一键差异化（请保存）');
        return;
      }
      if (!nodeId) {
        message.error('缺少目标节点');
        return;
      }
      const anchor = findOutlineNode(tree, nodeId);
      if (!anchor && mode !== 'diff') {
        message.error('目标节点不存在');
        return;
      }

      if (mode === 'add_child') {
        const kids = assignIdsToPreview(preview, nodeId, Math.min(6, (anchor?.level ?? 1) + 1));
        setTree((prev) => appendChildren(prev, nodeId, kids));
        setExpandedKeys((prev) => {
          const trail = collectAncestorKeys(tree, nodeId) ?? [nodeId];
          const set = new Set([...prev.map(String), ...trail]);
          return Array.from(set);
        });
      } else if (mode === 'add_sibling') {
        const siblings = assignIdsToPreview(preview, anchor?.parent_id ?? null, anchor?.level ?? 1);
        setTree((prev) => insertSiblingsAfter(prev, nodeId, siblings));
      } else if (mode === 'optimize') {
        const [nextRoot] = assignIdsToPreview(preview, anchor?.parent_id ?? null, anchor?.level ?? 1);
        if (!nextRoot) {
          message.error('预览无效');
          return;
        }
        setTree((prev) => replaceNodeSubtree(prev, nodeId, nextRoot));
        setExpandedKeys((prev) => {
          const trail = collectAncestorKeys(tree, nodeId) ?? [nodeId];
          const set = new Set([...prev.map(String), ...trail]);
          return Array.from(set);
        });
      } else {
        // 节点差异化：替换子节点
        const kids = assignIdsToPreview(preview, nodeId, Math.min(6, (anchor?.level ?? 1) + 1));
        setTree((prev) => replaceChildren(prev, nodeId, kids));
        setExpandedKeys((prev) => {
          const trail = collectAncestorKeys(tree, nodeId) ?? [nodeId];
          const set = new Set([...prev.map(String), ...trail, nodeId]);
          return Array.from(set);
        });
      }
      setEmpty(false);
      setAiEditOpen(false);
      message.success('已应用到本地目录（请保存）');
    },
    [tree, setTree, setEmpty, message],
  );

  // 对齐小晓：仅允许从手柄发起拖拽（捕获阶段拦截，避免 rc-tree 整行 dragging）
  useEffect(() => {
    const wrap = treeWrapRef.current;
    if (!wrap) return;

    const onMouseDownCapture = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      const handle = target?.closest?.('.outline-drag-handle') as HTMLElement | null;
      dragFromHandleRef.current = Boolean(
        handle && !handle.classList.contains('is-disabled') && !generating,
      );
    };

    const clearAllow = () => {
      dragFromHandleRef.current = false;
    };

    const onDragStartCapture = (e: DragEvent) => {
      if (!dragFromHandleRef.current) {
        e.preventDefault();
        e.stopPropagation();
      }
      dragFromHandleRef.current = false;
    };

    wrap.addEventListener('mousedown', onMouseDownCapture, true);
    wrap.addEventListener('mouseup', clearAllow, true);
    wrap.addEventListener('dragend', clearAllow, true);
    wrap.addEventListener('dragstart', onDragStartCapture, true);
    return () => {
      wrap.removeEventListener('mousedown', onMouseDownCapture, true);
      wrap.removeEventListener('mouseup', clearAllow, true);
      wrap.removeEventListener('dragend', clearAllow, true);
      wrap.removeEventListener('dragstart', onDragStartCapture, true);
    };
  }, [generating]);

  const onTreeDragStart = useCallback<NonNullable<TreeProps['onDragStart']>>(
    ({ event, node }) => {
      setTreeDragging(true);
      try {
        event.dataTransfer.effectAllowed = 'move';
      } catch {
        /* ignore */
      }
      const title = plainTitleById.get(String(node.key)) || '目录节点';
      const ghost = document.createElement('div');
      ghost.className = 'outline-tree-drag-preview';
      ghost.textContent = title;
      document.body.appendChild(ghost);
      try {
        event.dataTransfer.setDragImage(ghost, 16, 14);
      } catch {
        /* 部分环境不支持自定义拖影 */
      }
      window.setTimeout(() => ghost.remove(), 0);
    },
    [plainTitleById],
  );

  const onTreeDragEnd = useCallback<NonNullable<TreeProps['onDragEnd']>>(() => {
    setTreeDragging(false);
  }, []);

  const onTreeDrop = useCallback<NonNullable<TreeProps['onDrop']>>(
    (info) => {
      setTreeDragging(false);
      if (generating) return;
      const dragId = String(info.dragNode.key);
      const dropId = String(info.node.key);
      const dropPos = info.node.pos.split('-');
      const dropOffset = info.dropPosition - Number(dropPos[dropPos.length - 1]);
      let position: OutlineDropPosition;
      if (!info.dropToGap) {
        position = 'inside';
      } else if (dropOffset === -1) {
        position = 'before';
      } else {
        position = 'after';
      }
      setTree((prev) => {
        const next = moveOutlineNode(prev, dragId, dropId, position);
        if (next === prev && dragId !== dropId) {
          message.warning('无法移动到该位置');
        }
        return next;
      });
    },
    [generating, setTree, message],
  );

  const onRemoveNode = useCallback((nodeId: string) => {
    const runRemove = () => {
      setTree((prev) => {
        const next = removeNode(prev, nodeId);
        setEmpty(next.length === 0);
        return next;
      });
    };
    if (nodeHasDescendants(tree, nodeId)) {
      modal.confirm({
        title: '删除节点',
        content: '将同时删除其下所有子节点，是否继续？',
        okText: '删除',
        okButtonProps: { danger: true },
        cancelText: '取消',
        onOk: runRemove,
      });
    } else {
      runRemove();
    }
  }, [tree, setTree, setEmpty, modal]);

  const onCopyOutline = useCallback(async () => {
    if (displayTree.length === 0) {
      message.warning('暂无目录可复制');
      return;
    }
    try {
      // 与右栏所见一致：预览未发布时复制 preview，否则复制正式树
      await navigator.clipboard.writeText(formatOutlineText(displayTree));
      message.success('已复制到剪贴板');
    } catch {
      message.error('复制失败');
    }
  }, [displayTree, message]);

  const onClearOutline = useCallback(() => {
    modal.confirm({
      title: '删除目录',
      content: '将清空当前预览目录（若已有正式树，需再点保存才会写入服务端）',
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: () => {
        setTree([]);
        setPreviewTree([]);
        setPreviewUnpublished(false);
        setEmpty(true);
        setExpandedKeys([]);
      },
    });
  }, [modal, setTree, setEmpty, setPreviewTree, setPreviewUnpublished]);

  const treeData = useMemo<DataNode[]>(() => {
    const base = toTreeData(displayTree);
    const plainTitle = (key: string) => plainTitleById.get(key) ?? '';
    return mapTreeEditable({
      nodes: base,
      editId,
      editTitle,
      plainTitle,
      setEditId,
      setEditTitle,
      onCommit: (nodeId, title) => setTree((prev) => updateTitleInTree(prev, nodeId, title)),
      onOpenExpand: (nid, mode) => openAiEdit(mode, nid),
      onQuickAddChild: onAddChild,
      onOpenOptimize: (nid) => openAiEdit('optimize', nid),
      onOpenDiff: (nid) => openAiEdit('diff', nid),
      onRemove: onRemoveNode,
      nodeLevel: (id) => levelById.get(id) ?? 1,
      actionsDisabled: generating,
    });
  }, [
    displayTree,
    setTree,
    editId,
    editTitle,
    plainTitleById,
    levelById,
    onAddChild,
    onRemoveNode,
    openAiEdit,
    generating,
  ]);

  const nodeCount = useMemo(() => flattenOutlineNodes(displayTree).length, [displayTree]);
  const leafCount = useMemo(() => countLeaves(displayTree), [displayTree]);
  const allNodeKeys = useMemo(
    () => flattenOutlineNodes(displayTree).map((n) => n.id),
    [displayTree],
  );

  /** 展开 level < maxVisible 的节点，使「展示 N 级」时第 N 级可见 */
  const keysToShowLevel = useCallback(
    (maxVisibleLevel: number) =>
      flattenOutlineNodes(displayTree)
        .filter((n) => n.level < maxVisibleLevel)
        .map((n) => n.id),
    [displayTree],
  );

  // 目录节点集变化时全部展开；渲染期同步（首次也同步一次），避免 effect 内同步 setState
  const [syncedNodeKeys, setSyncedNodeKeys] = useState<Key[] | null>(null);
  if (syncedNodeKeys !== allNodeKeys) {
    setSyncedNodeKeys(allNodeKeys);
    setExpandedKeys(allNodeKeys);
  }

  return {
    aiEditOpen,
    setAiEditOpen,
    aiEditMode,
    aiEditNodeId,
    aiSourceNode,
    openAiEdit,
    onAiApply,
    expandedKeys,
    setExpandedKeys,
    treeWrapRef,
    treeDragging,
    treeData,
    onTreeDragStart,
    onTreeDragEnd,
    onTreeDrop,
    onCopyOutline,
    onClearOutline,
    nodeCount,
    leafCount,
    allNodeKeys,
    keysToShowLevel,
  };
}
