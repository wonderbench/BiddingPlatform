import { DownOutlined, ReloadOutlined, RightOutlined } from '@ant-design/icons';
import { Alert, Button, Dropdown, Input, Space, Spin, message } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ApiError,
  confirmPlan,
  generatePlan,
  getPlan,
  pollJobUntilDone,
  savePlan,
} from '../../api/client';
import { WritingFooterBar, WritingShell } from '../../layouts/WritingShell';

export function WritingPlanPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const [content, setContent] = useState('');
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [empty, setEmpty] = useState(true);

  const loadPlan = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    try {
      const plan = await getPlan(id);
      setContent(plan.content_md);
      setEmpty(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setContent('');
        setEmpty(true);
      } else {
        const msg = err instanceof ApiError ? err.message : '加载失败';
        message.error(msg);
      }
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
    try {
      const { job_id } = await generatePlan(id);
      const job = await pollJobUntilDone(job_id);
      if (job.status === 'failed') {
        message.error(job.error || '生成失败，可手动编辑后保存');
        return;
      }
      await loadPlan();
      message.success('规划已生成');
      setEmpty(false);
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
      await savePlan(id, { content_md: content });
      message.success('已保存');
      setEmpty(false);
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
              <Button icon={<DownOutlined />}>回退</Button>
            </Dropdown>
          }
          center={
            <Space>
              <Button icon={<ReloadOutlined />} loading={generating} onClick={() => void onGenerate()}>
                {empty ? '生成规划' : '重新生成'}
              </Button>
              <Button onClick={() => void onSave()} loading={saving}>
                保存
              </Button>
              <Button type="primary" size="large" loading={saving} onClick={() => void onConfirmNext()}>
                下一步：生成方案目录
              </Button>
            </Space>
          }
        />
      }
    >
      <Spin spinning={loading || generating}>
        <div className="writing-split">
          {empty ? (
            <Alert
              type="info"
              showIcon
              message="尚无写作规划"
              description="可点击「生成规划」调用 AI，或直接在下方编辑后保存。"
              style={{ marginBottom: 12 }}
            />
          ) : null}
          <div className="wc-doc-panel">
            <div className="wc-doc-head">
              <strong>项目规划</strong>
              <span className="meta">{content.length}/8000</span>
            </div>
            <Input.TextArea
              value={content}
              onChange={(e) => setContent(e.target.value.slice(0, 8000))}
              className="wc-doc-editor"
              autoSize={{ minRows: 22 }}
              placeholder="在此编写或粘贴写作规划…"
            />
          </div>
        </div>
      </Spin>
    </WritingShell>
  );
}
