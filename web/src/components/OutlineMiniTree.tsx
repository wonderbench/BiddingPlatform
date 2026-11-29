import type { ReactNode } from 'react';

import type { MiniNode } from './outlineMiniNodes';

/** 预览结果迷你树：仅展示层级与标题，供 AI 编辑弹窗确认生成范围。 */
export function OutlineMiniTree({
  nodes,
  highlightFromLevel,
}: {
  nodes: MiniNode[];
  highlightFromLevel?: number | null;
}) {
  if (!nodes.length) {
    return <div className="outline-ai-mini-tree-empty">（空）</div>;
  }

  const render = (list: MiniNode[], depth: number): ReactNode => (
    <ul className="outline-ai-mini-tree">
      {list.map((node) => {
        const highlighted = highlightFromLevel != null && node.level >= highlightFromLevel;
        return (
          <li key={node.id} className={highlighted ? 'is-highlight' : undefined}>
            <div
              className="outline-ai-mini-tree-row"
              style={{ paddingLeft: 8 + depth * 16 }}
              title={node.title}
            >
              {node.title}
            </div>
            {node.children?.length ? render(node.children, depth + 1) : null}
          </li>
        );
      })}
    </ul>
  );

  return render(nodes, 0);
}
