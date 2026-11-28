import { Alert, App, Button } from 'antd';
import { useState } from 'react';
import {
  ApiError,
  rewriteStaleChapters,
  waitJobTerminal,
  type ChapterPublic,
} from '../../../api/client';

/** 撰写页：项目事实变更后，提示受影响章节并一键按新事实重写。 */
export function StaleChaptersAlert({
  projectId,
  chapters,
  disabled,
  onDone,
}: {
  projectId: string;
  chapters: ChapterPublic[];
  disabled?: boolean;
  onDone: () => void;
}) {
  const { message } = App.useApp();
  const [running, setRunning] = useState(false);
  const stale = chapters.filter((c) => c.content_stale && (c.content_md ?? '').trim());
  if (!stale.length) return null;

  const run = async () => {
    setRunning(true);
    try {
      const result = await rewriteStaleChapters(projectId);
      if (!result.job_ids.length) {
        message.warning(result.skipped[0] ?? '没有可重写的章节');
        return;
      }
      message.info(`已提交 ${result.job_ids.length} 个章节按新事实重写`);
      // 重写 Job 由 Worker 串行执行；逐个等待终态后刷新列表
      for (const jobId of result.job_ids) {
        await waitJobTerminal(jobId).catch(() => undefined);
      }
      message.success('按新事实重写完成');
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '提交重写失败');
    } finally {
      setRunning(false);
      onDone();
    }
  };

  return (
    <Alert
      type="warning"
      showIcon
      message={`${stale.length} 个章节引用的项目事实已变更，内容可能不一致`}
      action={
        <Button size="small" loading={running} disabled={disabled} onClick={() => void run()}>
          按新事实重写
        </Button>
      }
    />
  );
}
