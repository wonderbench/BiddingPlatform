import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  DeleteOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import { Button, Collapse, Input, Modal, Tooltip, message } from 'antd';
import { useState } from 'react';
import { useResetKey } from '../hooks/useResetKey';
import {
  ApiError,
  deleteOutlineDirection,
  generateOutline,
  generateOutlineDirections,
  listOutlineDirections,
  regenerateOutlineDirection,
  updateOutlineDirection,
  waitJobTerminal,
  type OutlineDirectionPublic,
} from '../api/client';

type DraftRow = {
  id: string;
  title: string;
  content_md: string;
  regenLoading: boolean;
};

function toDrafts(items: OutlineDirectionPublic[]): DraftRow[] {
  return items.map((d) => ({
    id: d.id,
    title: d.title,
    content_md: d.content_md,
    regenLoading: false,
  }));
}

type Props = {
  open: boolean;
  projectId: string;
  directions: OutlineDirectionPublic[];
  /** 预览目录是否非空：保存并重生时决定是否再跑 generateOutline */
  hasOutlineTree: boolean;
  onCancel: () => void;
  /** 列表变更但不关闭（如整表重新生成） */
  onChanged: (items: OutlineDirectionPublic[]) => void;
  /** 保存完成并关闭；regeneratedOutline 时父页需重载预览树 */
  onSaved: (items: OutlineDirectionPublic[], regeneratedOutline?: boolean) => void;
};

export function DirectionsBatchEditModal(props: Props) {
  const key = useResetKey(props.open, [props.directions]);
  return <DirectionsBatchEditModalContent key={key} {...props} />;
}

function DirectionsBatchEditModalContent({
  open,
  projectId,
  directions,
  hasOutlineTree,
  onCancel,
  onChanged,
  onSaved,
}: Props) {
  // 外层以 key 在打开/directions 变化时重挂载，初值即重置结果
  const [rows, setRows] = useState<DraftRow[]>(() => toDrafts(directions));
  const [initialIds, setInitialIds] = useState<string[]>(() => directions.map((d) => d.id));
  const [activeKeys, setActiveKeys] = useState<string[]>(() =>
    directions[0] ? [directions[0].id] : [],
  );
  const [busy, setBusy] = useState(false);
  const [regenAllLoading, setRegenAllLoading] = useState(false);

  const patchRow = (id: string, patch: Partial<DraftRow>) => {
    setRows((prev) => prev.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  };

  const moveRow = (index: number, delta: number) => {
    setRows((prev) => {
      const next = [...prev];
      const target = index + delta;
      if (target < 0 || target >= next.length) return prev;
      const tmp = next[index];
      next[index] = next[target];
      next[target] = tmp;
      return next;
    });
  };

  const removeRow = (id: string) => {
    setRows((prev) => prev.filter((r) => r.id !== id));
    setActiveKeys((prev) => prev.filter((k) => k !== id));
  };

  const persistAll = async (): Promise<OutlineDirectionPublic[]> => {
    for (const row of rows) {
      if (!row.title.trim()) {
        throw new Error('请填写章节标题');
      }
    }
    const keepIds = new Set(rows.map((r) => r.id));
    const removed = initialIds.filter((id) => !keepIds.has(id));
    for (const id of removed) {
      await deleteOutlineDirection(projectId, id);
    }
    // 先写临时 sort 偏移，避免两两交换时冲突；再写最终序号
    const offset = rows.length + 100;
    for (let i = 0; i < rows.length; i += 1) {
      const row = rows[i];
      await updateOutlineDirection(projectId, row.id, {
        title: row.title.trim(),
        content_md: row.content_md,
        sort: offset + i,
      });
    }
    for (let i = 0; i < rows.length; i += 1) {
      await updateOutlineDirection(projectId, rows[i].id, { sort: i });
    }
    const listed = await listOutlineDirections(projectId);
    return listed.items;
  };

  const onSave = async (andRegenOutline: boolean) => {
    if (!projectId || rows.length === 0) {
      message.warning('至少保留一章编写方向');
      return;
    }
    setBusy(true);
    try {
      let items = await persistAll();
      if (andRegenOutline) {
        const { job_id: dirJobId } = await generateOutlineDirections(projectId);
        const dirJob = await waitJobTerminal(dirJobId);
        if (dirJob.status === 'failed') {
          message.error(dirJob.error || '编写方向重新生成失败');
          const listed = await listOutlineDirections(projectId);
          onSaved(listed.items, false);
          return;
        }
        const listed = await listOutlineDirections(projectId);
        items = listed.items;
        let treeOk = false;
        if (hasOutlineTree) {
          const { job_id: treeJobId } = await generateOutline(projectId);
          const treeJob = await waitJobTerminal(treeJobId);
          if (treeJob.status === 'failed') {
            message.error(treeJob.error || '目录树重新生成失败');
            onSaved(items, false);
            return;
          }
          treeOk = true;
        }
        message.success(treeOk ? '已保存并重新生成目录' : '已保存并重新生成编写方向');
        onSaved(items, treeOk);
        return;
      }
      message.success('已保存编写方向');
      onSaved(items, false);
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : '保存失败';
      message.error(msg);
    } finally {
      setBusy(false);
    }
  };

  const onRegenAll = async () => {
    if (!projectId) return;
    setRegenAllLoading(true);
    const timer = window.setInterval(() => {
      void listOutlineDirections(projectId)
        .then((listed) => {
          setRows(toDrafts(listed.items));
          onChanged(listed.items);
        })
        .catch(() => undefined);
    }, 300);
    try {
      const { job_id } = await generateOutlineDirections(projectId);
      const job = await waitJobTerminal(job_id);
      if (job.status === 'failed') {
        message.error(job.error || '重新生成失败');
        return;
      }
      const listed = await listOutlineDirections(projectId);
      const drafts = toDrafts(listed.items);
      setRows(drafts);
      setInitialIds(listed.items.map((d) => d.id));
      setActiveKeys(drafts[0] ? [drafts[0].id] : []);
      onChanged(listed.items);
      message.success('编写方向已重新生成');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '重新生成失败';
      message.error(msg);
    } finally {
      window.clearInterval(timer);
      setRegenAllLoading(false);
    }
  };

  const onRegenOne = async (id: string) => {
    if (!projectId) return;
    const row = rows.find((r) => r.id === id);
    if (!row) return;
    if (!row.title.trim()) {
      message.warning('请填写章节标题');
      return;
    }
    patchRow(id, { regenLoading: true });
    try {
      // 先落盘本章标题/正文，再触发单章重生成
      await updateOutlineDirection(projectId, id, {
        title: row.title.trim(),
        content_md: row.content_md,
      });
      const { job_id } = await regenerateOutlineDirection(projectId, id);
      const job = await waitJobTerminal(job_id);
      if (job.status === 'failed') {
        message.error(job.error || '本章重新生成失败');
        return;
      }
      const listed = await listOutlineDirections(projectId);
      const found = listed.items.find((d) => d.id === id);
      if (found) {
        patchRow(id, { content_md: found.content_md });
      }
      setActiveKeys((prev) => (prev.includes(id) ? prev : [...prev, id]));
      message.success('本章编写方向已重新生成');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '本章重新生成失败';
      message.error(msg);
    } finally {
      patchRow(id, { regenLoading: false });
    }
  };

  const anyRowLoading = rows.some((r) => r.regenLoading);
  const locked = busy || regenAllLoading || anyRowLoading;

  return (
    <Modal
      className="directions-batch-modal"
      title={
        <div className="directions-batch-modal-title-row">
          <span>编辑目录编写方向</span>
          <Button
            size="small"
            icon={<ReloadOutlined />}
            loading={regenAllLoading}
            disabled={busy || anyRowLoading}
            onClick={() => void onRegenAll()}
          >
            重新生成
          </Button>
        </div>
      }
      open={open}
      width={760}
      destroyOnClose
      onCancel={onCancel}
      maskClosable={!locked}
      closable={!locked}
      styles={{ body: { maxHeight: 'min(68vh, 560px)', overflowY: 'auto', paddingTop: 8 } }}
      footer={[
        <Button key="cancel" onClick={onCancel} disabled={locked}>
          取消
        </Button>,
        <Button
          key="save"
          loading={busy}
          disabled={regenAllLoading || anyRowLoading}
          onClick={() => void onSave(false)}
        >
          保存
        </Button>,
        <Button
          key="save-regen"
          type="primary"
          loading={busy}
          disabled={regenAllLoading || anyRowLoading}
          onClick={() => void onSave(true)}
        >
          保存并重新生成目录
        </Button>,
      ]}
    >
      <div className="directions-batch-modal-list">
        {rows.length === 0 ? (
          <div className="meta directions-batch-modal-empty">暂无编写方向</div>
        ) : (
          <Collapse
            className="directions-batch-collapse"
            bordered={false}
            expandIconPosition="end"
            activeKey={activeKeys}
            onChange={(keys) =>
              setActiveKeys(Array.isArray(keys) ? keys.map(String) : [String(keys)])
            }
            items={rows.map((row, idx) => ({
              key: row.id,
              className: 'directions-batch-collapse-item',
              label: (
                <div className="directions-batch-item-bar">
                  <span className="directions-batch-item-chap">第{idx + 1}章</span>
                  <Input
                    className="directions-batch-item-title"
                    value={row.title}
                    maxLength={100}
                    disabled={locked}
                    onClick={(e) => e.stopPropagation()}
                    onMouseDown={(e) => e.stopPropagation()}
                    onChange={(e) => patchRow(row.id, { title: e.target.value })}
                  />
                  <div
                    className="directions-batch-item-actions"
                    onClick={(e) => e.stopPropagation()}
                    onMouseDown={(e) => e.stopPropagation()}
                  >
                    <Tooltip title="下移">
                      <Button
                        type="text"
                        size="small"
                        icon={<ArrowDownOutlined />}
                        disabled={locked || idx >= rows.length - 1}
                        onClick={() => moveRow(idx, 1)}
                      />
                    </Tooltip>
                    <Tooltip title="上移">
                      <Button
                        type="text"
                        size="small"
                        icon={<ArrowUpOutlined />}
                        disabled={locked || idx <= 0}
                        onClick={() => moveRow(idx, -1)}
                      />
                    </Tooltip>
                    <Tooltip title="重新生成本章">
                      <Button
                        type="text"
                        size="small"
                        icon={<ReloadOutlined />}
                        loading={row.regenLoading}
                        disabled={busy || regenAllLoading}
                        onClick={() => void onRegenOne(row.id)}
                      />
                    </Tooltip>
                    <Tooltip title="删除">
                      <Button
                        type="text"
                        size="small"
                        danger
                        icon={<DeleteOutlined />}
                        disabled={locked || rows.length <= 1}
                        onClick={() => removeRow(row.id)}
                      />
                    </Tooltip>
                  </div>
                </div>
              ),
              children: (
                <div className="directions-batch-item-body">
                  <Input.TextArea
                    className="directions-batch-item-editor"
                    value={row.content_md}
                    disabled={locked}
                    placeholder="请填写目录编写方向"
                    onChange={(e) => patchRow(row.id, { content_md: e.target.value })}
                  />
                </div>
              ),
            }))}
          />
        )}
      </div>
    </Modal>
  );
}
