import { Alert, App, Button, Empty, Input, InputNumber, Popconfirm, Table } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  deleteModelPrice,
  listModelPrices,
  upsertModelPrice,
  type ModelPriceItem,
} from '../../../api/client';
import styles from './CostPanel.module.css';
import { formatTokens } from './costFormat';

type Props = { isAdmin: boolean; onChanged: () => void };

/** 模型单价（元 / 1M tokens）：管理员可编辑，未配置的模型成本显示「未定价」。 */
export function ModelPricePanel({ isAdmin, onChanged }: Props) {
  const { message } = App.useApp();
  const [rows, setRows] = useState<ModelPriceItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [model, setModel] = useState('');
  const [inPrice, setInPrice] = useState<number | null>(null);
  const [outPrice, setOutPrice] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);

  // 首次挂载时 loading/error 初值已是加载态，effect 内无需再同步置位
  const fetchRows = useCallback(async () => {
    try {
      setRows(await listModelPrices());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '单价加载失败');
    } finally {
      setLoading(false);
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    await fetchRows();
  }, [fetchRows]);

  useEffect(() => {
    // 经微任务调度，保证 setState 发生在异步回调而非 effect 同步段
    void Promise.resolve().then(fetchRows);
  }, [fetchRows]);

  const afterChange = (next: ModelPriceItem[]) => {
    setRows(next);
    onChanged();
  };

  const save = async () => {
    if (!model.trim() || inPrice === null || outPrice === null) return;
    setSaving(true);
    try {
      afterChange(await upsertModelPrice({ model: model.trim(), input_per_1m_cny: inPrice, output_per_1m_cny: outPrice }));
      setModel('');
      setInPrice(null);
      setOutPrice(null);
      message.success('单价已保存');
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const remove = async (m: string) => {
    try {
      afterChange(await deleteModelPrice(m));
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '删除失败');
    }
  };

  return (
    <div className={styles.section}>
      <h3 className={styles.sectionTitle}>模型单价（元 / 1M tokens）</h3>
      {isAdmin && (
        <div className={styles.priceForm}>
          <Input style={{ width: 220 }} placeholder="模型标识" value={model} onChange={(e) => setModel(e.target.value)} />
          <InputNumber min={0} precision={4} placeholder="输入单价" value={inPrice} onChange={setInPrice} />
          <InputNumber min={0} precision={4} placeholder="输出单价" value={outPrice} onChange={setOutPrice} />
          <Button
            type="primary"
            loading={saving}
            disabled={!model.trim() || inPrice === null || outPrice === null}
            onClick={() => void save()}
          >
            保存单价
          </Button>
        </div>
      )}
      {error ? (
        <Alert type="error" showIcon message={error} action={<Button size="small" onClick={() => void load()}>重试</Button>} />
      ) : (
        <Table<ModelPriceItem>
          rowKey="model"
          size="small"
          loading={loading}
          pagination={false}
          dataSource={rows}
          locale={{ emptyText: <Empty description="暂无模型" /> }}
          columns={[
            { title: '模型', dataIndex: 'model' },
            { title: '输入', dataIndex: 'input_per_1m_cny', width: 100, render: (v: number | null) => v ?? '未定价' },
            { title: '输出', dataIndex: 'output_per_1m_cny', width: 100, render: (v: number | null) => v ?? '未定价' },
            { title: '已用 Token', dataIndex: 'total_tokens', width: 110, render: (v: number) => formatTokens(v) },
            ...(isAdmin
              ? [
                  {
                    title: '操作',
                    width: 90,
                    render: (_: unknown, r: ModelPriceItem) =>
                      r.priced ? (
                        <Popconfirm title="删除后该模型成本将显示未定价" onConfirm={() => void remove(r.model)}>
                          <Button type="link" size="small" danger>删除</Button>
                        </Popconfirm>
                      ) : (
                        <Button
                          type="link"
                          size="small"
                          onClick={() => setModel(r.model)}
                        >
                          去定价
                        </Button>
                      ),
                  },
                ]
              : []),
          ]}
        />
      )}
    </div>
  );
}
