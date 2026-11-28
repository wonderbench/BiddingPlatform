import type { DataNode } from 'antd/es/tree';
import type { OutlineDirectionPublic, OutlineNodePublic } from '../../../api/client';
import type { OutlineGenPhase } from '../outlineJobAttach';

export function toTreeData(nodes: OutlineNodePublic[]): DataNode[] {
  return nodes.map((n) => ({
    key: n.id,
    title: n.title,
    children: n.children?.length ? toTreeData(n.children) : undefined,
  }));
}

export function updateTitleInTree(
  nodes: OutlineNodePublic[],
  id: string,
  title: string,
): OutlineNodePublic[] {
  return nodes.map((n) => {
    if (n.id === id) return { ...n, title };
    if (n.children?.length) {
      return { ...n, children: updateTitleInTree(n.children, id, title) };
    }
    return n;
  });
}

type DisplayInput<T> = {
  watching: boolean;
  genPhase: OutlineGenPhase;
  previewUnpublished: boolean;
  preview: T[];
  formal: T[];
};

/** 右栏目录：生成中（方向/目录）不回落正式树，避免「已完成又在生成」错觉 */
export function pickDisplayTree(i: DisplayInput<OutlineNodePublic>): OutlineNodePublic[] {
  if (i.watching && (i.genPhase === 'directions' || i.genPhase === 'tree')) return i.preview;
  return (i.watching || i.previewUnpublished) && i.preview.length > 0 ? i.preview : i.formal;
}

export function pickDisplayDirections(
  i: Pick<DisplayInput<OutlineDirectionPublic>, 'watching' | 'previewUnpublished' | 'preview' | 'formal'>,
): OutlineDirectionPublic[] {
  return (i.watching || i.previewUnpublished) && i.preview.length > 0 ? i.preview : i.formal;
}

export function outlineStatusHint(genPhase: OutlineGenPhase, cancelPending: boolean): string | null {
  if (genPhase === 'reconnecting') return '连接中断，后台任务可能仍在运行，可刷新继续跟踪…';
  if (cancelPending) return '正在取消，即将停止输出…';
  if (genPhase === 'directions') return '编写方向生成中，请勿离开…';
  if (genPhase === 'tree') return '预览目录生成中（编写方向完成后的第二段）…';
  if (genPhase === 'alloc') return '智能分配篇幅中…';
  return null;
}
