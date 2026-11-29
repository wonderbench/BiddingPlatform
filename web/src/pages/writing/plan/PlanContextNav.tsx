import { DownOutlined, RightOutlined } from '@ant-design/icons';
import { Table } from 'antd';
import { useState } from 'react';
import type { BoqItem } from '../../../api/client';
import type { PlanOutlineItem } from '../../../utils/planOutline';
import type { ScoreItem } from '../../../utils/scoreItems';
import { PlanKnowledgeReadonly } from './PlanKnowledgeReadonly';

type CtxKey = 'score' | 'overview' | 'boq';

type Props = {
  projectId: string;
  projectTitle: string;
  knowledgeIds: string[];
  planOutline: PlanOutlineItem[];
  generating: boolean;
  scoreItems: ScoreItem[];
  overview: string;
  boqItems: BoqItem[];
  boqText: string;
  onJumpOutline: (index: number) => void;
};

/** 规划页左栏：只读 Step1 上下文 + 规划大纲。 */
export function PlanContextNav({
  projectId,
  projectTitle,
  knowledgeIds,
  planOutline,
  generating,
  scoreItems,
  overview,
  boqItems,
  boqText,
  onJumpOutline,
}: Props) {
  const [ctxOpen, setCtxOpen] = useState<CtxKey | null>(null);
  /** 规划大纲（从正文标题抽出）默认展开，位于左栏最上 */
  const [outlineOpen, setOutlineOpen] = useState(true);

  const toggleCtx = (key: CtxKey) => {
    setCtxOpen((prev) => (prev === key ? null : key));
  };

  return (
    <aside className="wc-side-nav plan-context-nav">
      <div className="wc-side-title" title={projectTitle}>
        {projectTitle || '本方案'}
      </div>
      <div style={{ padding: '8px 12px 4px', fontSize: 12 }}>
        <div style={{ color: 'var(--color-text-secondary)', marginBottom: 4 }}>引用知识库</div>
        <PlanKnowledgeReadonly projectId={projectId} knowledgeIds={knowledgeIds} />
      </div>
      <button
        type="button"
        className={`wc-side-group-head ${outlineOpen ? 'is-open' : ''}`}
        onClick={() => setOutlineOpen((v) => !v)}
      >
        <span>规划大纲</span>
        {outlineOpen ? <DownOutlined /> : <RightOutlined />}
      </button>
      {outlineOpen ? (
        <div className="plan-context-body plan-outline-body">
          {planOutline.length ? (
            <ul className="plan-outline-list">
              {planOutline.map((item, index) => (
                <li key={`${item.level}-${index}-${item.title}`}>
                  <button
                    type="button"
                    className={`plan-outline-item level-${item.level}`}
                    title={item.title}
                    onClick={() => onJumpOutline(index)}
                  >
                    {item.title}
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <span className="meta">
              {generating ? '生成中，大纲将随正文出现…' : '暂无大纲（生成或编辑标题后显示）'}
            </span>
          )}
        </div>
      ) : null}
      <button
        type="button"
        className={`wc-side-group-head ${ctxOpen === 'score' ? 'is-open' : ''}`}
        onClick={() => toggleCtx('score')}
      >
        <span>按技术评分项</span>
        {ctxOpen === 'score' ? <DownOutlined /> : <RightOutlined />}
      </button>
      {ctxOpen === 'score' ? (
        <div className="plan-context-body">
          {scoreItems.length ? (
            <Table
              size="small"
              pagination={false}
              rowKey="id"
              dataSource={scoreItems}
              columns={[
                { title: '名称', dataIndex: 'name', ellipsis: true },
                { title: '分', dataIndex: 'points', width: 48 },
              ]}
            />
          ) : (
            <span className="meta">暂无评分项</span>
          )}
        </div>
      ) : null}
      <button
        type="button"
        className={`wc-side-group-head ${ctxOpen === 'overview' ? 'is-open' : ''}`}
        onClick={() => toggleCtx('overview')}
      >
        <span>工程概况</span>
        {ctxOpen === 'overview' ? <DownOutlined /> : <RightOutlined />}
      </button>
      {ctxOpen === 'overview' ? (
        <pre className="plan-context-body pre">{overview.trim() || '暂无概况'}</pre>
      ) : null}
      <button
        type="button"
        className={`wc-side-group-head ${ctxOpen === 'boq' ? 'is-open' : ''}`}
        onClick={() => toggleCtx('boq')}
      >
        <span>工程量清单</span>
        {ctxOpen === 'boq' ? <DownOutlined /> : <RightOutlined />}
      </button>
      {ctxOpen === 'boq' ? (
        <div className="plan-context-body">
          {boqItems.length ? (
            <Table
              size="small"
              pagination={{ pageSize: 6, size: 'small' }}
              rowKey={(_, i) => String(i)}
              dataSource={boqItems}
              scroll={{ x: true }}
              columns={[
                { title: '名称', dataIndex: 'name', ellipsis: true },
                { title: '量', dataIndex: 'qty', width: 56 },
                { title: '限价', dataIndex: 'price', width: 64 },
              ]}
            />
          ) : (
            <pre className="pre" style={{ margin: 0, whiteSpace: 'pre-wrap' }}>
              {boqText.trim() || '暂无清单'}
            </pre>
          )}
        </div>
      ) : null}
    </aside>
  );
}
