import { HistoryOutlined } from '@ant-design/icons';
import { App, Button, Empty, List, Modal, Space, Tag, Typography } from 'antd';
import dayjs from 'dayjs';
import { useCallback, useState } from 'react';
import {
  ApiError,
  listRevisionSnapshots,
  restoreRevisionSnapshot,
  type ProjectSnapshot,
} from '../../api/client';
import { clearJob } from './jobSession';

const STEP_LABEL: Record<string, string> = {
  extract: '提取基础信息',
  plan: '项目规划',
  outline: '方案目录',
  write: '方案正文',
  export: '导出',
};

const REASON_LABEL: Record<string, { text: string; color: string }> = {
  rollback: { text: '回退前', color: 'default' },
  pre_restore: { text: '恢复前', color: 'processing' },
};

/** 恢复被标段校验拦截时后端给出的原因；其余错误返回 null。 */
function lotConflictReason(err: unknown): 'lot_unknown' | 'lot_mismatch' | null {
  if (!(err instanceof ApiError) || err.code !== 40922) return null;
  const reason = (err.data as { reason?: string } | null | undefined)?.reason;
  return reason === 'lot_unknown' || reason === 'lot_mismatch' ? reason : null;
}

function stepLabel(step: string): string {
  return STEP_LABEL[step] ?? step;
}

/** 写标顶栏「回退历史」：列出回退 / 恢复前自动保存的快照并一键恢复。 */
export function RollbackHistoryButton({ projectId }: { projectId: string }) {
  const { message, modal } = App.useApp();
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [items, setItems] = useState<ProjectSnapshot[]>([]);
  const [keepLimit, setKeepLimit] = useState(0);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await listRevisionSnapshots(projectId);
      setItems(data.items);
      setKeepLimit(data.keep_limit);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '加载回退历史失败');
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  const openModal = () => {
    setOpen(true);
    void load();
  };

  const runRestore = async (snap: ProjectSnapshot, confirmUnknownLot: boolean) => {
    try {
      const result = confirmUnknownLot
        ? await restoreRevisionSnapshot(projectId, snap.id, true)
        : await restoreRevisionSnapshot(projectId, snap.id);
      for (const kind of ['plan', 'outline', 'write'] as const) clearJob(kind, projectId);
      message.success(
        result.skipped_refs > 0
          ? `已恢复（${result.skipped_refs} 条知识/配图引用的对象已删除，未恢复）`
          : '已恢复',
      );
      // 整页重载：各步骤页面均持有本地状态，统一从服务端重新拉取
      window.location.assign(`/bids/${projectId}/${result.restored_step}`);
    } catch (err) {
      if (!confirmUnknownLot && lotConflictReason(err) === 'lot_unknown') {
        // 旧快照未记录标段：交给用户二次确认，不直接报错
        confirmUnknownLotRestore(snap);
        return;
      }
      // 已提示错误即可关闭确认框；不再抛出，否则 onOk 返回被拒绝的 Promise 无人处理
      message.error(err instanceof ApiError ? err.message : '恢复失败');
    }
  };

  const confirmUnknownLotRestore = (snap: ProjectSnapshot) => {
    modal.confirm({
      title: '该快照未记录所属标段',
      content:
        '多标段项目无法确认这份快照属于哪个标段。若强行恢复，可能把其他标段的规划、目录与正文覆盖到当前标段。恢复前会自动保存当前状态，并记录本次确认。',
      okText: '仍要恢复',
      okButtonProps: { danger: true },
      onOk: () => runRestore(snap, true),
    });
  };

  const confirmRestore = (snap: ProjectSnapshot) => {
    modal.confirm({
      title: `恢复到「${stepLabel(snap.from_step)}」时的状态？`,
      content:
        '将用该快照覆盖当前的规划、目录与正文，并取消进行中的生成任务。当前状态会先自动保存一份快照，可再恢复回来。',
      okText: '确认恢复',
      onOk: () => runRestore(snap, false),
    });
  };

  return (
    <>
      <Button size="small" type="text" icon={<HistoryOutlined />} onClick={openModal}>
        回退历史
      </Button>
      <Modal
        title="回退历史"
        open={open}
        onCancel={() => setOpen(false)}
        footer={null}
        width={640}
        destroyOnHidden
      >
        <Typography.Paragraph type="secondary">
          每次回退或恢复前自动保存，保留最近 {keepLimit || '若干'} 份。
        </Typography.Paragraph>
        {error ? (
          <Space direction="vertical">
            <Typography.Text type="danger">{error}</Typography.Text>
            <Button size="small" onClick={() => void load()}>
              重试
            </Button>
          </Space>
        ) : (
          <List
            loading={loading}
            dataSource={items}
            locale={{ emptyText: <Empty description="暂无回退记录" /> }}
            renderItem={(snap) => {
              const reason = REASON_LABEL[snap.reason] ?? { text: snap.reason, color: 'default' };
              return (
                <List.Item
                  actions={[
                    <Button key="restore" size="small" onClick={() => confirmRestore(snap)}>
                      恢复
                    </Button>,
                  ]}
                >
                  <List.Item.Meta
                    title={
                      <Space size={8}>
                        <Tag color={reason.color}>{reason.text}</Tag>
                        <span>
                          {stepLabel(snap.from_step)} → {stepLabel(snap.to_step)}
                        </span>
                      </Space>
                    }
                    description={
                      <Space size={12} wrap>
                        <span>{dayjs(snap.created_at).format('YYYY-MM-DD HH:mm:ss')}</span>
                        <span>规划{snap.has_plan ? '有' : '无'}</span>
                        <span>目录 {snap.outline_nodes} 节</span>
                        <span>
                          正文 {snap.chapters_with_content}/{snap.chapters} 章
                        </span>
                      </Space>
                    }
                  />
                </List.Item>
              );
            }}
          />
        )}
      </Modal>
    </>
  );
}
