import { SearchOutlined } from '@ant-design/icons';
import { Alert, App, Button, List, Modal, Radio, Spin, Typography } from 'antd';
import { useEffect, useState } from 'react';
import {
  ApiError,
  checkChapterTerminology,
  type TerminologyCheckPublic,
} from '../../../api/client';
import styles from './WriteTerminologyPanel.module.css';

interface WriteTerminologyPanelProps {
  projectId: string | undefined;
  currentChapterId: string | undefined;
}

export function WriteTerminologyPanel({ projectId, currentChapterId }: WriteTerminologyPanelProps) {
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [scope, setScope] = useState<'project' | 'chapter'>('project');
  // 已完成检查的请求键；与当前键不一致即视为加载中（派生，避免在 effect 内同步 setState）
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const [result, setResult] = useState<TerminologyCheckPublic | null>(null);

  const requestKey = `${scope}|${currentChapterId ?? ''}`;
  const loading = open && !!projectId && settledKey !== requestKey;

  useEffect(() => {
    if (!open || !projectId) return;
    let cancelled = false;
    void (async () => {
      try {
        const data = await checkChapterTerminology(
          projectId,
          scope === 'chapter' && currentChapterId ? { chapter_id: currentChapterId } : undefined,
        );
        if (!cancelled) setResult(data);
      } catch (error) {
        if (!cancelled) message.error(error instanceof ApiError ? error.message : '术语检查失败');
      } finally {
        if (!cancelled) setSettledKey(requestKey);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, projectId, scope, currentChapterId, requestKey, message]);

  const closeModal = () => {
    setOpen(false);
    setSettledKey(null);
  };

  return (
    <>
      <Button size="small" icon={<SearchOutlined />} onClick={() => setOpen(true)}>
        术语检查
      </Button>
      <Modal title="术语检查" open={open} onCancel={closeModal} footer={null} width={720}>
        <Radio.Group
          value={scope}
          onChange={(event) => setScope(event.target.value)}
          className={styles.scope}
        >
          <Radio.Button value="project">全文</Radio.Button>
          <Radio.Button value="chapter" disabled={!currentChapterId}>当前章</Radio.Button>
        </Radio.Group>
        {loading ? <div className={styles.loading}><Spin /></div> : null}
        {!loading && result && !result.applicable ? (
          <Alert type="info" showIcon message="当前项目行业未启用术语检查" />
        ) : null}
        {!loading && result?.applicable && !result.enabled ? (
          <Alert
            type="warning"
            showIcon
            message="术语检查尚未启用"
            description={`规则包 ${result.pack_version} 尚无经业务确认的生产规则；当前未执行命中判断。`}
          />
        ) : null}
        {!loading && result?.applicable && result.enabled && result.hit_count === 0 ? (
          <Alert type="success" showIcon message="未发现已发布规则命中" />
        ) : null}
        {!loading && result?.enabled && result.hit_count > 0 ? (
          <List
            className={styles.list}
            dataSource={result.items ?? []}
            renderItem={(item) => (
              <List.Item>
                <List.Item.Meta
                  title={`${item.chapter_title} · 第 ${item.line} 行 · ${item.matched_text}`}
                  description={<><Typography.Text type="secondary">{item.excerpt}</Typography.Text><br />建议：{item.suggestion}</>}
                />
              </List.Item>
            )}
          />
        ) : null}
      </Modal>
    </>
  );
}
