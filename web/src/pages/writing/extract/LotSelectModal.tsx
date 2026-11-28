import { App, Button, Modal, Radio, Table } from 'antd';
import type { LotOption } from '../../../api/client';
import type { EntryDraft } from './useEntryDraft';

/** 分包选择弹窗 */
export function LotSelectModal({
  d,
  confirmLotSelection,
}: {
  d: EntryDraft;
  confirmLotSelection: () => Promise<void>;
}) {
  const { message } = App.useApp();
  const {
    lots,
    selectedLotId,
    lotRules,
    lotModalOpen,
    setLotModalOpen,
    lotPick,
    setLotPick,
  } = d;
  return (
    <Modal
      title="分包选择"
      open={lotModalOpen}
      onCancel={() => {
        // 首次必选：允许关，但提示未选则清单仍全量
        setLotModalOpen(false);
        if (!selectedLotId && lots.length >= 2) {
          message.info('未选择标段时清单仍显示全量；可随时在方案名称下「分包选择」');
        }
      }}
      width={720}
      destroyOnClose
      footer={[
        <Button key="cancel" onClick={() => setLotModalOpen(false)}>
          取消
        </Button>,
        <Button key="ok" type="primary" onClick={() => void confirmLotSelection()}>
          确认
        </Button>,
      ]}
    >
      {lotRules ? (
        <div style={{ marginBottom: 16 }}>
          <div style={{ fontWeight: 600, marginBottom: 6 }}>文件规则提醒信息汇总</div>
          <div
            style={{
              maxHeight: 140,
              overflow: 'auto',
              color: 'var(--color-text-secondary)',
              fontSize: 13,
              lineHeight: 1.6,
            }}
          >
            {lotRules}
          </div>
        </div>
      ) : null}
      <div style={{ fontWeight: 600, marginBottom: 8 }}>分包列表</div>
      <Radio.Group
        style={{ width: '100%' }}
        value={lotPick || undefined}
        onChange={(e) => setLotPick(e.target.value)}
      >
        <Table
          size="small"
          pagination={false}
          rowKey="id"
          dataSource={lots}
          onRow={(row) => ({
            onClick: () => setLotPick(row.id),
            style: { cursor: 'pointer' },
          })}
          columns={[
            {
              title: '',
              width: 48,
              render: (_: unknown, row: LotOption) => <Radio value={row.id} />,
            },
            { title: '分包名称', dataIndex: 'name' },
            {
              title: '分包简介',
              render: (_: unknown, row: LotOption) => {
                const parts = [
                  row.brief,
                  row.attachment,
                  row.budget ? `预算约 ${row.budget} 元` : null,
                ].filter(Boolean);
                return parts.join(' · ') || '—';
              },
            },
            {
              title: '投标截止日期',
              dataIndex: 'end_date',
              width: 140,
              render: (v: string | null | undefined) => v || '—',
            },
          ]}
        />
      </Radio.Group>
      <p className="meta" style={{ marginTop: 12 }}>
        确认后仅按所选标段过滤清单；已保存目录/规划不会自动作废。
      </p>
    </Modal>
  );
}
