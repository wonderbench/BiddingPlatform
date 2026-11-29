import { App, Button, Drawer, InputNumber, Space, Table } from 'antd';
import { useState } from 'react';
import { ApiError, setProjectBudget, type CostBreakdownItem, type ProjectCostItem } from '../../../api/client';
import styles from './CostPanel.module.css';
import { COST_STATUS_LABEL, formatCny, formatTokens, operationLabel } from './costFormat';

type Props = {
  project: ProjectCostItem | null;
  isAdmin: boolean;
  onClose: () => void;
  onBudgetSaved: () => void;
};

function BreakdownTable({ title, rows, labelOf }: { title: string; rows: CostBreakdownItem[]; labelOf: (k: string) => string }) {
  return (
    <div className={styles.section}>
      <h3 className={styles.sectionTitle}>{title}</h3>
      <Table<CostBreakdownItem>
        rowKey="key"
        size="small"
        pagination={false}
        dataSource={rows}
        columns={[
          { title: '名称', dataIndex: 'key', render: (k: string) => labelOf(k) },
          { title: '调用', dataIndex: 'calls', width: 64 },
          { title: '输入', dataIndex: 'prompt_tokens', width: 80, render: (v: number) => formatTokens(v) },
          { title: '输出', dataIndex: 'completion_tokens', width: 80, render: (v: number) => formatTokens(v) },
          {
            title: '成本',
            dataIndex: 'est_cost_cny',
            width: 90,
            render: (v: number | null, r) => (r.cost_status === 'partial' ? `${formatCny(v)}*` : formatCny(v)),
          },
        ]}
      />
    </div>
  );
}

/** 项目成本下钻：按环节 / 按模型拆分，管理员可设软预算。 */
export function CostDetailDrawer({ project, isAdmin, onClose, onBudgetSaved }: Props) {
  const { message } = App.useApp();
  const [budget, setBudget] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);

  // 切换/刷新项目时在渲染期同步预算输入框
  const [prevProject, setPrevProject] = useState(project);
  if (project !== prevProject) {
    setPrevProject(project);
    setBudget(project?.budget_cny ?? null);
  }

  const save = async (value: number | null) => {
    if (!project) return;
    setSaving(true);
    try {
      await setProjectBudget(project.project_id, value);
      message.success(value === null ? '已关闭预算提醒' : '预算已保存');
      onBudgetSaved();
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Drawer
      open={project !== null}
      onClose={onClose}
      width={560}
      title={project ? (project.title ?? project.project_id) : ''}
      destroyOnHidden
    >
      {project && (
        <>
          <div className={styles.cards}>
            <div className={styles.card}>
              <div className={styles.cardLabel}>预估成本</div>
              <div className={styles.cardValue}>{formatCny(project.est_cost_cny)}</div>
              <div className={styles.cardHint}>{COST_STATUS_LABEL[project.cost_status] ?? project.cost_status}</div>
            </div>
            <div className={styles.card}>
              <div className={styles.cardLabel}>输入 / 输出</div>
              <div className={styles.cardValue}>
                {formatTokens(project.prompt_tokens)} / {formatTokens(project.completion_tokens)}
              </div>
            </div>
            <div className={styles.card}>
              <div className={styles.cardLabel}>LLM 调用</div>
              <div className={styles.cardValue}>{project.calls}</div>
            </div>
          </div>
          {project.cost_status === 'partial' && (
            <div className={styles.muted}>* 含未定价模型，金额仅为已定价部分</div>
          )}

          <BreakdownTable title="按环节" rows={project.by_operation} labelOf={operationLabel} />
          <BreakdownTable title="按模型" rows={project.by_model} labelOf={(k) => k} />

          <div className={styles.section}>
            <h3 className={styles.sectionTitle}>软预算（仅提醒，不阻断生成）</h3>
            {isAdmin ? (
              <Space>
                <InputNumber
                  min={0.01}
                  step={1}
                  precision={2}
                  prefix="¥"
                  placeholder="未设置"
                  value={budget}
                  onChange={(v) => setBudget(v)}
                />
                <Button type="primary" loading={saving} disabled={budget === null} onClick={() => void save(budget)}>
                  保存
                </Button>
                <Button loading={saving} disabled={project.budget_cny === null} onClick={() => void save(null)}>
                  关闭提醒
                </Button>
              </Space>
            ) : (
              <span>{project.budget_cny === null ? '未设置' : formatCny(project.budget_cny)}</span>
            )}
          </div>
        </>
      )}
    </Drawer>
  );
}
