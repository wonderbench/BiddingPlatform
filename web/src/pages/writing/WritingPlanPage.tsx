import { DownOutlined, ReloadOutlined, RightOutlined } from '@ant-design/icons';
import { Button, Dropdown, Input, Space, Spin, Table, message } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ApiError,
  confirmPlan,
  fetchProject,
  generatePlan,
  getJob,
  getParseResult,
  getPlan,
  savePlan,
  type BoqItem,
  type PlanPublic,
} from '../../api/client';
import { WritingFooterBar, WritingShell } from '../../layouts/WritingShell';
import { coerceScoreItems, type ScoreItem } from '../../utils/scoreItems';

const PLAN_CHAR_LIMIT = 8000;

type CtxKey = 'score' | 'overview' | 'boq';

/**
 * Step2 项目规划：左栏只读 Step1 上下文，右栏规划稿。
 * 生成走 Job + 流式落库，前端短轮询 getPlan 预览。
 */
export function WritingPlanPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const [content, setContent] = useState('');
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [empty, setEmpty] = useState(true);
  const [truncated, setTruncated] = useState(false);
  const [projectTitle, setProjectTitle] = useState('');
  const [ctxOpen, setCtxOpen] = useState<CtxKey | null>('score');
  const [overview, setOverview] = useState('');
  const [scoreItems, setScoreItems] = useState<ScoreItem[]>([]);
  const [boqItems, setBoqItems] = useState<BoqItem[]>([]);
  const [boqText, setBoqText] = useState('');

  const applyPlan = (plan: PlanPublic) => {
    setContent(plan.content_md || '');
    setEmpty(!plan.content_md?.trim());
    setTruncated(Boolean(plan.truncated));
  };

  const loadPlan = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    try {
      const [plan, project] = await Promise.all([
        getPlan(id).catch((err: unknown) => {
          if (err instanceof ApiError && err.status === 404) return null;
          throw err;
        }),
        fetchProject(id).catch(() => null),
      ]);
      if (project) setProjectTitle(project.title || '');
      if (plan) {
        applyPlan(plan);
      } else {
        setContent('');
        setEmpty(true);
        setTruncated(false);
      }
      try {
        const parse = await getParseResult(id);
        const ov = parse.overview;
        let summary = '';
        if (ov && typeof ov === 'object' && !Array.isArray(ov)) {
          const s = (ov as Record<string, unknown>).summary;
          summary = typeof s === 'string' ? s : '';
        }
        setOverview(summary);
        setScoreItems(coerceScoreItems(parse.scores));
        setBoqItems(Array.isArray(parse.boq_items) ? (parse.boq_items as BoqItem[]) : []);
        setBoqText(typeof parse.boq === 'string' ? parse.boq : '');
      } catch {
        /* 无解析结果时左栏空态即可 */
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '加载失败';
      message.error(msg);
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void loadPlan();
  }, [loadPlan]);

  const onGenerate = async () => {
    if (!id) return;
    setGenerating(true);
    setContent('');
    setEmpty(true);
    setTruncated(false);
    try {
      const { job_id } = await generatePlan(id);
      // 生成中轮询落库预览（Worker 流式增量写入 content_md）
      const started = Date.now();
      for (;;) {
        if (Date.now() - started > 10 * 60 * 1000) {
          message.warning('生成超时，请稍后刷新或手动编辑');
          await loadPlan();
          return;
        }
        await new Promise((r) => window.setTimeout(r, 900));
        try {
          const preview = await getPlan(id);
          if (preview.content_md) {
            setContent(preview.content_md);
            setEmpty(false);
          }
        } catch {
          /* 尚无行或 404：继续等 */
        }
        const job = await getJob(job_id);
        if (job.status === 'failed') {
          message.error(job.error || '生成失败，可手动编辑后保存');
          await loadPlan();
          return;
        }
        if (job.status === 'succeeded') {
          const plan = await getPlan(id);
          applyPlan(plan);
          if (plan.truncated) {
            message.warning('已达字数上限，已按段落边界截断');
          } else {
            message.success('规划已生成');
          }
          return;
        }
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '生成失败';
      message.error(msg);
    } finally {
      setGenerating(false);
    }
  };

  const onSave = async () => {
    if (!id) return;
    setSaving(true);
    try {
      const plan = await savePlan(id, { content_md: content });
      applyPlan(plan);
      message.success(plan.truncated ? '已保存（超长已截断）' : '已保存');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '保存失败';
      message.error(msg);
    } finally {
      setSaving(false);
    }
  };

  const onConfirmNext = async () => {
    if (!id) return;
    if (!content.trim()) {
      message.warning('请先编写或生成规划内容');
      return;
    }
    setSaving(true);
    try {
      await savePlan(id, { content_md: content });
      await confirmPlan(id);
      navigate(`/bids/${id}/outline`);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '无法进入下一步';
      message.error(msg);
    } finally {
      setSaving(false);
    }
  };

  const toggleCtx = (key: CtxKey) => {
    setCtxOpen((prev) => (prev === key ? null : key));
  };

  return (
    <WritingShell
      step="plan"
      bidId={id}
      reached="plan"
      footer={
        <WritingFooterBar
          left={
            <Dropdown
              menu={{
                items: [
                  {
                    key: 'extract',
                    label: '提取基础信息',
                    onClick: () => navigate(`/bids/${id}/extract`),
                  },
                ],
              }}
            >
              <Button icon={<DownOutlined />} disabled={generating}>
                回退
              </Button>
            </Dropdown>
          }
          center={
            generating ? (
              <span className="meta">项目规划生成中，请勿离开…</span>
            ) : (
              <Space>
                <Button
                  icon={<ReloadOutlined />}
                  loading={generating}
                  onClick={() => void onGenerate()}
                >
                  {empty ? '生成规划' : '重新生成'}
                </Button>
                <Button onClick={() => void onSave()} loading={saving} disabled={generating}>
                  保存
                </Button>
              </Space>
            )
          }
          right={
            <Button
              type="primary"
              size="large"
              loading={saving}
              disabled={generating}
              onClick={() => void onConfirmNext()}
            >
              下一步：生成方案目录
            </Button>
          }
        />
      }
    >
      <Spin spinning={loading}>
        <div className={`writing-split has-aside plan-layout${generating ? ' is-generating' : ''}`}>
          <aside className="wc-side-nav plan-context-nav">
            <div className="wc-side-title" title={projectTitle}>
              {projectTitle || '本方案'}
            </div>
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
              <pre className="plan-context-body pre">
                {overview.trim() || '暂无概况'}
              </pre>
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

          <div className="wc-doc-panel">
            <div className="wc-doc-head">
              <strong>项目规划</strong>
              <span className="meta">
                {content.length}/{PLAN_CHAR_LIMIT}
                {truncated ? ' · 已截断' : ''}
              </span>
            </div>
            <Input.TextArea
              value={content}
              onChange={(e) => setContent(e.target.value)}
              className="wc-doc-editor"
              autoSize={{ minRows: 22 }}
              placeholder="在此编写或粘贴写作规划…"
              disabled={generating}
            />
          </div>
        </div>
      </Spin>
    </WritingShell>
  );
}
