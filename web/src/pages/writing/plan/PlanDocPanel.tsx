import { ReloadOutlined } from '@ant-design/icons';
import { Alert, Button, Input, Segmented, Space, Spin } from 'antd';
import { PlanMarkdownPreview } from '../../../components/PlanMarkdownPreview';
import type { PlanViewMode } from './planHelpers';

type Props = {
  content: string;
  previewContent: string;
  generating: boolean;
  streamPhase: 'idle' | 'queued' | 'streaming';
  truncated: boolean;
  failReason: string | null;
  loadFailed: boolean;
  viewMode: PlanViewMode;
  onViewModeChange: (mode: PlanViewMode) => void;
  onContentChange: (text: string) => void;
  onRetryLoad: () => void;
};

/** 规划页右栏：规划稿（预览/编辑）及失败/加载态。 */
export function PlanDocPanel({
  content,
  previewContent,
  generating,
  streamPhase,
  truncated,
  failReason,
  loadFailed,
  viewMode,
  onViewModeChange,
  onContentChange,
  onRetryLoad,
}: Props) {
  return (
    <div className="wc-doc-panel">
      {failReason && !generating ? (
        <Alert
          type="warning"
          showIcon
          style={{ margin: '8px 12px 0' }}
          message={`生成未完整发布：${failReason}`}
          description="已保留草稿预览。请编辑充实后保存，或重新生成后再进入目录。"
        />
      ) : null}
      <div className="wc-doc-head">
        <strong>项目规划</strong>
        <Space size="middle">
          <span className="meta">
            {content.length} 字
            {truncated ? ' · 已安全截断' : ''}
            {streamPhase === 'queued' ? ' · 排队中' : ''}
            {streamPhase === 'streaming' ? ' · 输出中' : ''}
          </span>
          <Segmented
            size="small"
            value={viewMode}
            disabled={generating && !content.trim()}
            onChange={(v) => onViewModeChange(v as PlanViewMode)}
            options={[
              { label: '预览', value: 'preview' },
              { label: '编辑', value: 'edit' },
            ]}
          />
        </Space>
      </div>
      {loadFailed && !generating ? (
        <div style={{ padding: '24px 12px', textAlign: 'center' }}>
          <p className="meta">规划加载失败，可能是网络波动。服务端正式稿未受影响。</p>
          <Button icon={<ReloadOutlined />} onClick={onRetryLoad}>
            重试加载
          </Button>
        </div>
      ) : generating && !content.trim() ? (
        <div className="plan-stream-placeholder meta" style={{ padding: '24px 12px' }}>
          <Spin size="small" />{' '}
          {streamPhase === 'streaming' ? '正在写入…' : '排队中，即将开始输出…'}
        </div>
      ) : null}
      {!loadFailed &&
        (viewMode === 'preview' ? (
          <PlanMarkdownPreview
            content={generating ? previewContent : content}
            emptyHint="点击生成或切换到编辑编写项目规划"
          />
        ) : (
          <Input.TextArea
            value={content}
            onChange={(e) => onContentChange(e.target.value)}
            className="wc-doc-editor"
            autoSize={{ minRows: 22 }}
            placeholder="在此编写或粘贴项目规划 Markdown…"
            disabled={generating}
          />
        ))}
    </div>
  );
}
