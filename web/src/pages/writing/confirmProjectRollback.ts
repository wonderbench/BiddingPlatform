import { Modal, message } from 'antd';
import { ApiError, rollbackProject, type ProjectRollbackTo } from '../../api/client';
import { clearJob, type JobSessionKind } from './jobSession';

const COPY: Record<
  ProjectRollbackTo,
  { title: string; content: string; clearKinds: JobSessionKind[] }
> = {
  extract: {
    title: '回退到提取基础信息？',
    content: '将清空规划稿及之后的目录、正文，并取消进行中的生成任务。此操作不可撤销。',
    clearKinds: ['plan', 'outline', 'write'],
  },
  plan: {
    title: '回退到项目规划？',
    content: '将清空目录与正文，并取消进行中的生成任务。规划稿保留。此操作不可撤销。',
    clearKinds: ['outline', 'write'],
  },
  outline: {
    title: '回退到方案目录？',
    content: '将清空正文，并取消进行中的编写任务。目录保留。此操作不可撤销。',
    clearKinds: ['write'],
  },
};

/** 确认后调用 rollback，清理本步 session Job，再执行导航。 */
export function confirmProjectRollback(opts: {
  projectId: string;
  to: ProjectRollbackTo;
  onDone: () => void;
}): void {
  const meta = COPY[opts.to];
  Modal.confirm({
    title: meta.title,
    content: meta.content,
    okText: '确认回退',
    okButtonProps: { danger: true },
    onOk: async () => {
      try {
        await rollbackProject(opts.projectId, opts.to);
        for (const kind of meta.clearKinds) clearJob(kind, opts.projectId);
        message.success('已回退');
        opts.onDone();
      } catch (err) {
        message.error(err instanceof ApiError ? err.message : '回退失败');
        throw err;
      }
    },
  });
}
