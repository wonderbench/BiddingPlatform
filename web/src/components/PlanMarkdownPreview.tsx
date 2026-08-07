import type { Components } from 'react-markdown';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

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

  let headingIdx = 0;
  const heading =
    (Tag: 'h1' | 'h2' | 'h3'): NonNullable<Components['h1']> =>
    ({ children }) => {
      const id = `plan-outline-${headingIdx}`;
      headingIdx += 1;
      return <Tag id={id}>{children}</Tag>;
    };

  return (
    <div className="plan-md-preview">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: heading('h1'),
          h2: heading('h2'),
          h3: heading('h3'),
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
