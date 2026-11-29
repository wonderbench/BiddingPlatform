import { InboxOutlined } from '@ant-design/icons';
import {
  App,
  Badge,
  Button,
  Drawer,
  Empty,
  List,
  Popconfirm,
  Segmented,
  Space,
  TreeSelect,
} from 'antd';
import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  attachProposalPending,
  discardProposalPending,
  listProposalPending,
  type ChapterPublic,
  type OutlineNodePublic,
  type ProposalPendingList,
} from '../../../api/client';
import styles from './ImportProposal.module.css';

type Props = {
  projectId: string;
  tree: OutlineNodePublic[];
  chapterByNode: Map<string, ChapterPublic>;
  disabled?: boolean;
  /** 挂接后需要刷新章节列表 */
  onChanged: () => void;
};

type Pending = NonNullable<ProposalPendingList['items']>[number];
type TargetState = { nodeId?: string; mode: 'replace' | 'append' };

function toTreeData(nodes: OutlineNodePublic[]): Array<Record<string, unknown>> {
  return nodes.map((n) => {
    const isLeaf = !n.children?.length;
    return {
      value: n.id,
      title: n.title,
      // 只有叶子能承载正文
      selectable: isLeaf,
      children: isLeaf ? undefined : toTreeData(n.children ?? []),
    };
  });
}

/** 已有方案扩写：未映射章节的待处理区（挂到章节 / 丢弃）。 */
export function ProposalPendingDrawer({
  projectId,
  tree,
  chapterByNode,
  disabled,
  onChanged,
}: Props) {
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<Pending[]>([]);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [targets, setTargets] = useState<Record<string, TargetState>>({});
  const treeData = useMemo(() => toTreeData(tree), [tree]);

  const reload = useCallback(async () => {
    try {
      const data = await listProposalPending(projectId);
      setItems(data.items ?? []);
    } catch {
      setItems([]);
    }
  }, [projectId]);

  useEffect(() => {
    // 章节列表刷新（含导入完成）时同步拉取待处理区
    let cancelled = false;
    listProposalPending(projectId)
      .then((data) => {
        if (!cancelled) setItems(data.items ?? []);
      })
      .catch(() => {
        if (!cancelled) setItems([]);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, chapterByNode]);

  const patchTarget = (id: string, patch: Partial<TargetState>) =>
    setTargets((prev) => ({ ...prev, [id]: { ...prev[id], mode: prev[id]?.mode ?? 'replace', ...patch } }));

  const attach = async (item: Pending) => {
    const target = targets[item.id];
    if (!target?.nodeId) {
      message.warning('请先选择要挂接的章节');
      return;
    }
    const chapter = chapterByNode.get(target.nodeId);
    setBusyId(item.id);
    try {
      await attachProposalPending(projectId, item.id, {
        outline_node_id: target.nodeId,
        expected_version: chapter?.version ?? 1,
        mode: target.mode,
      });
      message.success('已挂到章节');
      await reload();
      onChanged();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '挂接失败');
      onChanged();
    } finally {
      setBusyId(null);
    }
  };

  const discard = async (item: Pending) => {
    setBusyId(item.id);
    try {
      await discardProposalPending(projectId, item.id);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '丢弃失败');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <>
      <Badge count={items.length} size="small" offset={[-4, 4]}>
        <Button icon={<InboxOutlined />} disabled={disabled} onClick={() => setOpen(true)}>
          待处理区
        </Button>
      </Badge>
      <Drawer
        title="待处理区：未对应目录的原文章节"
        open={open}
        onClose={() => setOpen(false)}
        width={460}
      >
        {items.length === 0 ? (
          <Empty description="没有待处理的章节" />
        ) : (
          <List
            dataSource={items}
            renderItem={(item) => {
              const target = targets[item.id];
              const hasExisting = target?.nodeId
                ? (chapterByNode.get(target.nodeId)?.content_md ?? '').trim().length > 0 ||
                  (chapterByNode.get(target.nodeId)?.content_chars ?? 0) > 0
                : false;
              return (
                <List.Item>
                  <div className={styles.drawerItem}>
                    <div className={styles.drawerItemHead}>
                      <span className={styles.drawerTitle} title={item.title}>
                        {item.title}
                      </span>
                      <Popconfirm
                        title="丢弃该章节？"
                        okText="丢弃"
                        cancelText="取消"
                        onConfirm={() => void discard(item)}
                      >
                        <Button size="small" danger type="text" disabled={busyId === item.id}>
                          丢弃
                        </Button>
                      </Popconfirm>
                    </div>
                    <p className={styles.drawerPreview}>{item.content_md}</p>
                    <div className={styles.attachRow}>
                      <TreeSelect
                        size="small"
                        showSearch
                        treeNodeFilterProp="title"
                        treeDefaultExpandAll
                        placeholder="挂到章节…"
                        treeData={treeData}
                        value={target?.nodeId}
                        onChange={(v) => patchTarget(item.id, { nodeId: v })}
                        popupMatchSelectWidth={false}
                      />
                      <Space>
                        {hasExisting ? (
                          <Segmented
                            size="small"
                            value={target?.mode ?? 'replace'}
                            options={[
                              { value: 'replace', label: '覆盖' },
                              { value: 'append', label: '追加' },
                            ]}
                            onChange={(v) => patchTarget(item.id, { mode: v as 'replace' | 'append' })}
                          />
                        ) : null}
                        <Button
                          size="small"
                          type="primary"
                          loading={busyId === item.id}
                          disabled={!target?.nodeId}
                          onClick={() => void attach(item)}
                        >
                          挂到章节
                        </Button>
                      </Space>
                    </div>
                  </div>
                </List.Item>
              );
            }}
          />
        )}
      </Drawer>
    </>
  );
}
