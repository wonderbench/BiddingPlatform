import { ProfileOutlined } from '@ant-design/icons';
import { App, Badge, Button, Drawer, Empty, Input, List, Space, Spin, Tag, Typography } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  listProjectFacts,
  patchProjectFact,
  resolveProjectFact,
  type ProjectFactPublic,
} from '../../api/client';
import { FactConflictItem, type FactResolvePayload } from './FactConflictItem';
import { factsBadgeCount, isResolvableConflict } from './factConflicts';
import { onProjectFactsChanged } from './factsEvents';

const FACT_LABEL: Record<string, string> = {
  project_name: '项目名称',
  project_no: '项目编号',
  purchaser: '采购人/招标人',
  location: '项目地点',
  duration: '工期/服务期',
  budget: '预算/最高限价',
  scale: '建设规模',
  scope: '招标范围',
};

const STATUS_TAG: Record<string, { text: string; color: string }> = {
  confirmed: { text: '已确认', color: 'success' },
  extracted: { text: '待确认', color: 'default' },
  conflict: { text: '有冲突', color: 'error' },
  rejected: { text: '已弃用', color: 'default' },
};

function FactRow({
  fact,
  busy,
  onPatch,
}: {
  fact: ProjectFactPublic;
  busy: boolean;
  onPatch: (payload: { fact_value?: string; status?: string }) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(fact.fact_value);
  const tag = STATUS_TAG[fact.status] ?? { text: fact.status, color: 'default' };

  const saveValue = async () => {
    await onPatch({ fact_value: draft, status: 'confirmed' });
    setEditing(false);
  };

  return (
    <List.Item
      actions={
        editing
          ? [
              <Button key="save" size="small" type="primary" loading={busy} onClick={saveValue}>
                保存并确认
              </Button>,
              <Button
                key="cancel"
                size="small"
                onClick={() => {
                  setDraft(fact.fact_value);
                  setEditing(false);
                }}
              >
                取消
              </Button>,
            ]
          : [
              fact.status !== 'confirmed' ? (
                <Button
                  key="confirm"
                  size="small"
                  loading={busy}
                  onClick={() => void onPatch({ status: 'confirmed' })}
                >
                  确认
                </Button>
              ) : null,
              <Button key="edit" size="small" type="link" onClick={() => setEditing(true)}>
                修改
              </Button>,
              fact.status !== 'rejected' ? (
                <Button
                  key="reject"
                  size="small"
                  type="link"
                  danger
                  loading={busy}
                  onClick={() => void onPatch({ status: 'rejected' })}
                >
                  弃用
                </Button>
              ) : null,
            ].filter(Boolean)
      }
    >
      <List.Item.Meta
        title={
          <Space size={8}>
            <span>{FACT_LABEL[fact.fact_key] ?? fact.fact_key}</span>
            <Tag color={tag.color}>{tag.text}</Tag>
          </Space>
        }
        description={
          editing ? (
            <Input.TextArea
              value={draft}
              autoSize={{ minRows: 1, maxRows: 4 }}
              maxLength={2000}
              onChange={(e) => setDraft(e.target.value)}
            />
          ) : (
            <Typography.Text>{fact.fact_value || '（空）'}</Typography.Text>
          )
        }
      />
    </List.Item>
  );
}

/** 写标顶栏「项目事实」：统一口径表，仅「已确认」的事实会注入正文撰写。 */
export function ProjectFactsButton({ projectId }: { projectId: string }) {
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [facts, setFacts] = useState<ProjectFactPublic[]>([]);
  const [busyId, setBusyId] = useState<string | null>(null);
  // 切换项目时在渲染期恢复加载态，避免 effect 内同步 setState
  const [prevProjectId, setPrevProjectId] = useState(projectId);
  if (projectId !== prevProjectId) {
    setPrevProjectId(projectId);
    setLoading(true);
    setError(null);
  }

  const load = useCallback(
    () =>
      listProjectFacts(projectId)
        .then((data) => setFacts(data.items))
        .catch((err) => {
          setError(err instanceof ApiError ? err.message : '加载项目事实失败');
        })
        .finally(() => setLoading(false)),
    [projectId],
  );

  useEffect(() => {
    void load();
    // 补遗上传后事实候选变化，刷新角标
    return onProjectFactsChanged(() => {
      setLoading(true);
      setError(null);
      void load();
    });
  }, [load]);

  const patch = async (fact: ProjectFactPublic, payload: { fact_value?: string; status?: string }) => {
    setBusyId(fact.id);
    try {
      const updated = await patchProjectFact(projectId, fact.id, payload);
      setFacts((prev) => prev.map((f) => (f.id === updated.id ? updated : f)));
      message.success(
        payload.fact_value !== undefined && payload.fact_value !== fact.fact_value
          ? '已更新；引用旧值的章节会标记为待更新'
          : '已保存',
      );
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '保存失败');
    } finally {
      setBusyId(null);
    }
  };

  const resolve = async (fact: ProjectFactPublic, payload: FactResolvePayload) => {
    setBusyId(fact.id);
    try {
      const updated = await resolveProjectFact(projectId, fact.id, payload);
      setFacts((prev) => prev.map((f) => (f.id === updated.id ? updated : f)));
      message.success(
        updated.fact_value !== fact.fact_value
          ? '已裁决；引用旧值的章节会标记为待更新'
          : '已保留当前值',
      );
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '裁决失败');
    } finally {
      setBusyId(null);
    }
  };

  const pending = factsBadgeCount(facts);

  return (
    <>
      <Badge count={pending} size="small" offset={[-4, 4]}>
        <Button size="small" type="text" icon={<ProfileOutlined />} onClick={() => setOpen(true)}>
          项目事实
        </Button>
      </Badge>
      <Drawer title="项目事实" open={open} onClose={() => setOpen(false)} width={560}>
        <Typography.Paragraph type="secondary">
          仅「已确认」的事实会注入正文撰写；修改已确认的值后，引用旧值的章节会标记为待更新。补遗与原文冲突时保留当前值，由你裁决，补遗通常以最新为准。
        </Typography.Paragraph>
        {loading && !facts.length ? (
          <Spin />
        ) : error ? (
          <Space direction="vertical">
            <Typography.Text type="danger">{error}</Typography.Text>
            <Button size="small" onClick={() => void load()}>
              重试
            </Button>
          </Space>
        ) : facts.length === 0 ? (
          <Empty description="确认解析结果后会自动提取项目事实" />
        ) : (
          <List
            dataSource={facts}
            renderItem={(fact) =>
              isResolvableConflict(fact) ? (
                <FactConflictItem
                  key={`${fact.id}:${fact.revision}:${fact.candidates?.length ?? 0}`}
                  fact={fact}
                  label={FACT_LABEL[fact.fact_key] ?? fact.fact_key}
                  busy={busyId === fact.id}
                  onResolve={(payload) => resolve(fact, payload)}
                />
              ) : (
              <FactRow
                key={`${fact.id}:${fact.revision}`}
                fact={fact}
                busy={busyId === fact.id}
                onPatch={(payload) => patch(fact, payload)}
              />
              )
            }
          />
        )}
      </Drawer>
    </>
  );
}
