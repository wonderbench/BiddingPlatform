import { Alert } from 'antd';
import type { ChapterPublic } from '../../../api/client';
import { StaleChaptersAlert } from './StaleChaptersAlert';

type Props = {
  projectId: string;
  error: string | null;
  partialErrors: string[];
  onClearPartialErrors: () => void;
  chapters: ChapterPublic[];
  writing: boolean;
  onReload: () => void;
};

/** 页顶提示条：加载错误、部分章节失败、正文过期提醒 */
export function WriteAlerts(p: Props) {
  const { partialErrors } = p;
  return (
    <>
      {p.error ? <Alert type="error" message={p.error} style={{ marginBottom: 12 }} /> : null}
      {partialErrors.length > 0 ? (
        <Alert
          type="warning"
          showIcon
          closable
          onClose={p.onClearPartialErrors}
          style={{ marginBottom: 12 }}
          message="部分章节未生成成功"
          description={
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {partialErrors.slice(0, 8).map((e) => (
                <li key={e}>{e}</li>
              ))}
              {partialErrors.length > 8 ? <li>…共 {partialErrors.length} 处</li> : null}
            </ul>
          }
        />
      ) : null}
      {p.projectId ? (
        <div style={{ marginBottom: 12 }}>
          <StaleChaptersAlert
            projectId={p.projectId}
            chapters={p.chapters}
            disabled={p.writing}
            onDone={p.onReload}
          />
        </div>
      ) : null}
    </>
  );
}
