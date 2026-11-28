import { EditOutlined, RightOutlined } from '@ant-design/icons';
import { Button, Collapse, Table } from 'antd';
import type { BoqItem, OutlineDirectionPublic } from '../../../api/client';
import type { ScoreItem } from '../../../utils/scoreItems';
import type { OutlineGenPhase } from '../outlineJobAttach';
import { directionSummary } from '../outlineRunSnapshot';

type Props = {
  projectTitle: string;
  ctxActiveKeys: string[];
  onCtxActiveKeysChange: (keys: string[]) => void;
  displayDirections: OutlineDirectionPublic[];
  generating: boolean;
  genPhase: OutlineGenPhase;
  previewUnpublished: boolean;
  scoreItems: ScoreItem[];
  overview: string;
  boqItems: BoqItem[];
  boqText: string;
  onEditAll: () => void;
  onEditDirection: (d: OutlineDirectionPublic) => void;
};

/** 左栏：目录编写方向 + 前序阶段只读上下文（评分 / 概况 / 清单） */
export function OutlineDirectionsPanel(p: Props) {
  const { generating, genPhase, displayDirections } = p;
  const hasDirections = displayDirections.length > 0;
  return (
    <aside className="wc-side-nav outline-dir-nav">
      <div className="wc-side-title" title={p.projectTitle}>
        {p.projectTitle || '本方案'}
      </div>
      <Collapse
        className="outline-ctx-collapse"
        bordered={false}
        expandIconPosition="end"
        activeKey={p.ctxActiveKeys}
        onChange={(keys) =>
          p.onCtxActiveKeysChange(Array.isArray(keys) ? keys.map(String) : [String(keys)])
        }
        items={[
          {
            key: 'directions',
            className: 'outline-ctx-item',
            label: (
              <div className="outline-ctx-label">
                <span>目录编写方向</span>
                <Button
                  type="link"
                  size="small"
                  className="outline-dir-edit-all"
                  icon={<EditOutlined />}
                  disabled={generating || !hasDirections}
                  onClick={(e) => {
                    e.stopPropagation();
                    if (!hasDirections) return;
                    p.onCtxActiveKeysChange(
                      p.ctxActiveKeys.includes('directions')
                        ? p.ctxActiveKeys
                        : [...p.ctxActiveKeys, 'directions'],
                    );
                    p.onEditAll();
                  }}
                >
                  编辑
                </Button>
              </div>
            ),
            children: hasDirections ? (
              <ul className="outline-dir-list">
                {displayDirections.map((d, idx) => (
                  <li key={d.id} className="outline-dir-item">
                    <button
                      type="button"
                      className="outline-dir-item-main"
                      disabled={generating}
                      title={d.title}
                      onClick={() => p.onEditDirection(d)}
                    >
                      <span className="outline-dir-item-text">
                        第{idx + 1}章 {d.title}
                        {generating && genPhase === 'directions' && !d.content_md.trim()
                          ? '（生成中…）'
                          : p.previewUnpublished && d.content_md.trim()
                            ? '（未发布预览）'
                            : generating && d.content_md.trim()
                              ? '（预览）'
                              : ''}
                      </span>
                      {directionSummary(d.content_md) ? (
                        <div className="meta outline-dir-summary">
                          {directionSummary(d.content_md)}
                        </div>
                      ) : null}
                    </button>
                    <Button
                      size="small"
                      className="outline-dir-modify"
                      icon={<EditOutlined />}
                      disabled={generating}
                      onClick={() => p.onEditDirection(d)}
                    >
                      修改
                    </Button>
                    <RightOutlined
                      className="outline-dir-chevron"
                      onClick={() => !generating && p.onEditDirection(d)}
                    />
                  </li>
                ))}
              </ul>
            ) : (
              <div className="meta outline-dir-empty">
                {generating ? '正在准备章节…' : '生成后将在此展示各章编写方向'}
              </div>
            ),
          },
          {
            key: 'score',
            className: 'outline-ctx-item',
            label: '按技术评分项',
            children: p.scoreItems.length ? (
              <Table
                size="small"
                pagination={false}
                rowKey="id"
                dataSource={p.scoreItems}
                columns={[
                  { title: '名称', dataIndex: 'name', ellipsis: true },
                  { title: '分', dataIndex: 'points', width: 48 },
                ]}
              />
            ) : (
              <span className="meta">暂无评分项</span>
            ),
          },
          {
            key: 'overview',
            className: 'outline-ctx-item',
            label: '工程概况',
            children: <pre className="outline-ctx-pre">{p.overview.trim() || '暂无概况'}</pre>,
          },
          {
            key: 'boq',
            className: 'outline-ctx-item',
            label: '工程量清单',
            children: p.boqItems.length ? (
              <Table
                size="small"
                pagination={{ pageSize: 6, size: 'small' }}
                rowKey={(_, i) => String(i)}
                dataSource={p.boqItems}
                scroll={{ x: true }}
                columns={[
                  { title: '名称', dataIndex: 'name', ellipsis: true },
                  { title: '量', dataIndex: 'qty', width: 56 },
                  { title: '限价', dataIndex: 'price', width: 64 },
                ]}
              />
            ) : (
              <pre className="outline-ctx-pre">{p.boqText.trim() || '暂无清单'}</pre>
            ),
          },
        ]}
      />
    </aside>
  );
}
