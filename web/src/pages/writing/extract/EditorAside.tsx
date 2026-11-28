import { Button, Input, Space, Table, Tooltip } from 'antd';
import { CompressOutlined, ExpandOutlined } from '@ant-design/icons';
import { emptyScoreItem } from '../../../utils/scoreItems';
import { ProcurementScopeList } from './ProcurementScopeList';
import { ScoreItemsEditor } from './ScoreItemsEditor';
import { boqEmptyHint } from './entryOptions';
import type { EntryDraft } from './useEntryDraft';

/** 右侧编辑区：评分项表格 / 采购需求 / 清单表格 / 文本编辑 */
export function EditorAside({ d }: { d: EntryDraft }) {
  const {
    overviewExtras,
    setManualDirty,
    boq,
    setBoq,
    scoreItems,
    editing,
    asideExpanded,
    exitAsideExpand,
    enterAsideExpand,
    closeAside,
    displayedBoqItems,
    procurementScope,
    showProcurementAsPrimary,
    editorValue,
    editorTitle,
    editingScoreTable,
    editScoreItems,
    setEditorValue,
  } = d;
  return (
    <aside className={`writing-split-aside${asideExpanded ? ' is-expanded' : ''}`}>
      <div className="aside-editor-head">
        <strong>{editorTitle}</strong>
        <Space>
          {editingScoreTable ? (
            <Button
              type="link"
              size="small"
              onClick={() => editScoreItems((prev) => [...prev, emptyScoreItem()])}
            >
              新增评分项
            </Button>
          ) : editing === 'boq' && showProcurementAsPrimary ? (
            <span className="meta">{procurementScope.items.length} 项</span>
          ) : editing === 'boq' && displayedBoqItems.length ? (
            <span className="meta">{displayedBoqItems.length} 条</span>
          ) : null}
          <Tooltip title={asideExpanded ? '退出展开' : '展开查看'}>
            <Button
              type="text"
              size="small"
              aria-label={asideExpanded ? '退出展开' : '展开查看'}
              icon={asideExpanded ? <CompressOutlined /> : <ExpandOutlined />}
              onClick={() => (asideExpanded ? exitAsideExpand() : enterAsideExpand())}
            />
          </Tooltip>
          <Button type="text" size="small" onClick={closeAside}>
            ×
          </Button>
        </Space>
      </div>
      {editingScoreTable ? (
        <div className="aside-editor-body" style={{ padding: 12, overflow: 'auto' }}>
              <ScoreItemsEditor scoreItems={scoreItems} editScoreItems={editScoreItems} />
        </div>
      ) : editing === 'boq' && showProcurementAsPrimary ? (
        <div className="aside-editor-body" style={{ padding: 12, overflow: 'auto' }}>
          <ProcurementScopeList
            scope={overviewExtras.procurement_scope}
            variant="aside"
          />
        </div>
      ) : editing === 'boq' && displayedBoqItems.length ? (
        <div className="aside-editor-body" style={{ padding: 12, overflow: 'auto' }}>
          <Table
            size="small"
            pagination={{ pageSize: 12, size: 'small' }}
            rowKey={(_, i) => String(i)}
            dataSource={displayedBoqItems}
            scroll={{ x: true }}
            locale={{ emptyText: boqEmptyHint }}
            columns={[
              { title: '分部', dataIndex: 'group', width: 110, ellipsis: true },
              { title: '序号', dataIndex: 'seq', width: 52 },
              { title: '项目名称', dataIndex: 'name', ellipsis: true },
              { title: '特征', dataIndex: 'feature', ellipsis: true, width: 140 },
              { title: '单位', dataIndex: 'unit', width: 52 },
              { title: '工程量', dataIndex: 'qty', width: 72 },
              { title: '限价', dataIndex: 'price', width: 80 },
            ]}
          />
          <div
            style={{
              marginTop: 10,
              color: 'var(--color-text-secondary)',
              fontSize: 12,
              lineHeight: 1.5,
            }}
          >
            清单以结构化表格查看（当前标段 {displayedBoqItems.length}{' '}
            条）。下方原文仅作补录/对照，非招文 Markdown 原文。
          </div>
          <Input.TextArea
            style={{ marginTop: 8 }}
            value={boq}
            onChange={(e) => {
              setManualDirty(true);
              setBoq(e.target.value);
            }}
            autoSize={{ minRows: 3, maxRows: 8 }}
            placeholder="可选：补录清单摘要文本（完整条目以表格为准）"
          />
        </div>
      ) : (
        <Input.TextArea
          value={editorValue}
          onChange={(e) => setEditorValue(e.target.value)}
          placeholder={`请填写或编辑${editorTitle}`}
          className="aside-editor-body"
        />
      )}
    </aside>
  );
}
