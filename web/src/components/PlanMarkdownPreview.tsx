import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

type Props = {
  content: string;
  emptyHint?: string;
};

/**
 * 规划稿 Markdown 预览（GFM，含表格）。只读，编辑仍走 TextArea。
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
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown>
    </div>
  );
}
