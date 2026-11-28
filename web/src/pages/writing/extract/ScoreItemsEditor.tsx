import { Button, Input, InputNumber, Popconfirm, Table } from 'antd';
import { DeleteOutlined } from '@ant-design/icons';
import { parseScoreTextToItems, type ScoreItem } from '../../../utils/scoreItems';

import type { Dispatch, SetStateAction } from 'react';
/** 评分项可编辑表格，并支持粘贴整段评分标准自动拆项 */
export function ScoreItemsEditor({
  scoreItems,
  editScoreItems,
}: {
  scoreItems: ScoreItem[];
  editScoreItems: Dispatch<SetStateAction<ScoreItem[]>>;
}) {
  return (
    <>
        <Table
          size="small"
          pagination={false}
          rowKey="id"
          dataSource={scoreItems}
          locale={{ emptyText: '暂无评分项，可新增或粘贴招文评分段落后自动拆分' }}
          columns={[
            {
              title: '名称',
              dataIndex: 'name',
              render: (_: unknown, row: ScoreItem) => (
                <Input
                  value={row.name}
                  placeholder="评分项名称"
                  onChange={(e) =>
                    editScoreItems((prev) =>
                      prev.map((it) =>
                        it.id === row.id ? { ...it, name: e.target.value } : it,
                      ),
                    )
                  }
                />
              ),
            },
            {
              title: '分值',
              dataIndex: 'points',
              width: 88,
              render: (_: unknown, row: ScoreItem) => (
                <InputNumber
                  value={typeof row.points === 'number' ? row.points : undefined}
                  min={0}
                  max={100}
                  style={{ width: '100%' }}
                  onChange={(v) =>
                    editScoreItems((prev) =>
                      prev.map((it) =>
                        it.id === row.id ? { ...it, points: v ?? null } : it,
                      ),
                    )
                  }
                />
              ),
            },
            {
              title: '细则',
              dataIndex: 'detail',
              render: (_: unknown, row: ScoreItem) => (
                <Input.TextArea
                  value={row.detail || ''}
                  autoSize={{ minRows: 1 }}
                  placeholder="评分细则"
                  onChange={(e) =>
                    editScoreItems((prev) =>
                      prev.map((it) =>
                        it.id === row.id ? { ...it, detail: e.target.value } : it,
                      ),
                    )
                  }
                />
              ),
            },
            {
              title: '',
              width: 48,
              render: (_: unknown, row: ScoreItem) => (
                <Popconfirm
                  title="确认删除该评分项？"
                  okText="删除"
                  cancelText="取消"
                  okButtonProps={{ danger: true }}
                  onConfirm={() =>
                    editScoreItems((prev) => prev.filter((it) => it.id !== row.id))
                  }
                >
                  <Button
                    type="link"
                    size="small"
                    danger
                    aria-label="删除评分项"
                    icon={<DeleteOutlined />}
                  />
                </Popconfirm>
              ),
            },
          ]}
        />
        <Input.TextArea
          style={{ marginTop: 12 }}
          rows={3}
          placeholder="也可粘贴整段评分标准文本，失焦后自动拆项"
          onBlur={(e) => {
            const v = e.target.value.trim();
            if (!v) return;
            editScoreItems(parseScoreTextToItems(v));
            e.target.value = '';
          }}
        />
    </>
  );
}
