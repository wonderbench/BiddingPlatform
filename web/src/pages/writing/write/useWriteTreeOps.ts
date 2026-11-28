import { App } from 'antd';
import { useCallback } from 'react';
import {
  ApiError,
  flattenOutlineNodes,
  type OutlineNodePublic,
} from '../../../api/client';
import {
  addChildNode,
  addSiblingAfter,
  collectLeafNodes,
  countContentChars,
  findOutlineNode,
  formatOutlineText,
  nodeHasDescendants,
  removeNode,
} from '../../../utils/outlineTreeOps';
import type { WriteData } from './useWriteData';
import type { WriteDrawer } from './useWriteDrawer';
import { loadWriteMetaMap, seedWriteMetaFromTree } from './writeMeta';
import { moveOutlineSibling, persistOutlineTree } from './writeOutlineStructure';

/** 正文页内的目录结构操作：每次改动立即带 expected_revision 落库，并同步章节与写作元数据。 */
export function useWriteTreeOps(id: string, data: WriteData, drawer: WriteDrawer) {
  const { message, modal } = App.useApp();
  const {
    tree,
    outlineRevision,
    chapterByNode,
    setTree,
    setOutlineRevision,
    setChapters,
    setWriteMeta,
    setExpandedKeys,
  } = data;
  const { drawerNodeId, setDrawerNodeId } = drawer;

  const keysToShowLevel = useCallback(
    (maxVisibleLevel: number) =>
      flattenOutlineNodes(tree)
        .filter((n) => n.level < maxVisibleLevel)
        .map((n) => n.id),
    [tree],
  );

  const onCopyOutline = async () => {
    const text = formatOutlineText(tree);
    if (!text) {
      message.warning('暂无目录可复制');
      return;
    }
    try {
      await navigator.clipboard.writeText(text);
      message.success('目录已复制');
    } catch {
      message.error('复制失败');
    }
  };

  const applyPersistedTree = async (nextTree: OutlineNodePublic[]) => {
    if (!id) return;
    const { nodes, chapters, revision } = await persistOutlineTree(id, nextTree, outlineRevision);
    setTree(nodes);
    setOutlineRevision(revision);
    setChapters(chapters);
    setWriteMeta(seedWriteMetaFromTree(nodes, loadWriteMetaMap(id)));
  };

  const onAddSibling = (nodeId: string) => {
    if (!id) return;
    const next = addSiblingAfter(tree, nodeId);
    void applyPersistedTree(next).catch((e) =>
      message.error(e instanceof ApiError ? e.message : '保存目录失败'),
    );
  };

  const onAddChild = (nodeId: string) => {
    if (!id) return;
    const next = addChildNode(tree, nodeId);
    setExpandedKeys((prev) => (prev.includes(nodeId) ? prev : [...prev, nodeId]));
    void applyPersistedTree(next).catch((e) =>
      message.error(e instanceof ApiError ? e.message : '保存目录失败'),
    );
  };

  const onMoveSibling = (nodeId: string, dir: 'up' | 'down') => {
    if (!id) return;
    const next = moveOutlineSibling(tree, nodeId, dir);
    if (next === tree) {
      message.warning(dir === 'up' ? '已在最前' : '已在最后');
      return;
    }
    void applyPersistedTree(next).catch((e) =>
      message.error(e instanceof ApiError ? e.message : '保存目录失败'),
    );
  };

  const onDeleteNode = (nodeId: string) => {
    if (!id) return;
    const node = findOutlineNode(tree, nodeId);
    if (!node) return;
    const isLeaf = !node.children?.length;
    const leafHits = isLeaf ? [node] : collectLeafNodes(node.children ?? []);
    const hasBody = leafHits.some(
      (n) => countContentChars(chapterByNode.get(n.id)?.content_md) > 0,
    );
    const hasKids = nodeHasDescendants(tree, nodeId);

    const run = () => {
      const next = removeNode(tree, nodeId);
      void applyPersistedTree(next)
        .then(() => {
          if (drawerNodeId === nodeId || leafHits.some((n) => n.id === drawerNodeId)) {
            setDrawerNodeId(null);
          }
          message.success('已删除');
        })
        .catch((e) => message.error(e instanceof ApiError ? e.message : '删除失败'));
    };

    if (hasBody) {
      modal.confirm({
        title: '删除节点',
        content: isLeaf
          ? '该节点已有正文，删除后正文可能丢失，是否继续？'
          : '子节点中已有正文，删除后正文可能丢失，是否继续？',
        okText: '删除',
        okButtonProps: { danger: true },
        onOk: run,
      });
      return;
    }
    if (hasKids) {
      modal.confirm({
        title: '删除节点',
        content: '将同时删除其下所有子节点，是否继续？',
        okText: '删除',
        okButtonProps: { danger: true },
        onOk: run,
      });
      return;
    }
    run();
  };

  return {
    keysToShowLevel,
    onCopyOutline,
    onAddSibling,
    onAddChild,
    onMoveSibling,
    onDeleteNode,
  };
}
