import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

type HastNode = {
  type: string;
  tagName?: string;
  properties?: Record<string, unknown>;
  children?: HastNode[];
};

/** 按文档顺序给 h1–h3 写入 plan-outline-N（纯函数改树，不在渲染期累加外部变量）。 */
function rehypeOutlineIds() {
  return (tree: HastNode) => {
    let idx = 0;
    const walk = (node: HastNode) => {
      if (node.type === 'element' && (node.tagName === 'h1' || node.tagName === 'h2' || node.tagName === 'h3')) {
        node.properties = { ...node.properties, id: `plan-outline-${idx}` };
        idx += 1;
      }
      node.children?.forEach(walk);
    };
    walk(tree);
  };
}

type Props = {
  content: string;
  emptyHint?: string;
};

/**
 * 规划稿 Markdown 预览（GFM，含表格）。只读，编辑仍走 TextArea。
 * h1–h3 带 plan-outline-N，供左栏大纲跳转。
 */
export function PlanMarkdownPreview({ content, emptyHint }: Props) {
  const text = content.trim();
  if (!text) {
    return (
      <div className="plan-md-preview is-empty meta">
        {emptyHint || '暂无内容'}
      </div>
    );
  }

  return (
    <div className="plan-md-preview">
      <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeOutlineIds]}>
        {content}
      </ReactMarkdown>
    </div>
  );
}
