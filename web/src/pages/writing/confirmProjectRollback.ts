import type { MessageInstance } from 'antd/es/message/interface';
import type { HookAPI as ModalHookAPI } from 'antd/es/modal/useModal';
import { ApiError, rollbackProject, type ProjectRollbackTo } from '../../api/client';
import { clearJob, type JobSessionKind } from './jobSession';

const COPY: Record<
  ProjectRollbackTo,
  { title: string; content: string; clearKinds: JobSessionKind[] }
> = {
  extract: {
    title: '回退到提取基础信息？',
    content: '将清空规划稿及之后的目录、正文，并取消进行中的生成任务。回退前会自动保存快照，可在顶栏「回退历史」中恢复。',
    clearKinds: ['plan', 'outline', 'write'],
  },
  plan: {
    title: '回退到项目规划？',
    content: '将清空目录与正文，并取消进行中的生成任务。规划稿保留。回退前会自动保存快照，可在顶栏「回退历史」中恢复。',
    clearKinds: ['outline', 'write'],
  },
  outline: {
    title: '回退到方案目录？',
    content: '将清空正文，并取消进行中的编写任务。目录保留。回退前会自动保存快照，可在顶栏「回退历史」中恢复。',
    clearKinds: ['write'],
  },
};

/** 确认后调用 rollback，清理本步 session Job，再执行导航。 */
export function confirmProjectRollback(opts: {
  projectId: string;
  to: ProjectRollbackTo;
  onDone: () => void;
  /** 由页面 App.useApp() 注入 */
  message: MessageInstance;
  modal: ModalHookAPI;
}): void {
  const meta = COPY[opts.to];
  opts.modal.confirm({
    title: meta.title,
    content: meta.content,
    okText: '确认回退',
    okButtonProps: { danger: true },
    onOk: async () => {
      try {
        await rollbackProject(opts.projectId, opts.to);
        for (const kind of meta.clearKinds) clearJob(kind, opts.projectId);
        opts.message.success('已回退');
        opts.onDone();
      } catch (err) {
        opts.message.error(err instanceof ApiError ? err.message : '回退失败');
        throw err;
      }
    },
  });
}
