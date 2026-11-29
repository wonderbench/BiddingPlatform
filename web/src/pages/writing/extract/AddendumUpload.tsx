import { PaperClipOutlined } from '@ant-design/icons';
import { App, Button, Space, Typography, Upload } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import {
  ApiError,
  listProjectSources,
  uploadProjectSource,
  type SourceFilePublic,
} from '../../../api/client';
import { notifyProjectFactsChanged } from '../factsEvents';
import styles from './addendumUpload.module.css';

/** 抽取步：补遗/澄清作为独立来源上传；与原文不一致的事实进入「项目事实」待裁决。 */
export function AddendumUpload({ projectId, disabled }: { projectId: string; disabled?: boolean }) {
  const { message } = App.useApp();
  const [items, setItems] = useState<SourceFilePublic[]>([]);
  const [busy, setBusy] = useState(false);

  // 列表仅作展示，失败返回 null 不阻断主流程
  const fetchAddenda = useCallback(async () => {
    try {
      const all = await listProjectSources(projectId);
      return all.filter((s) => s.kind === 'addendum');
    } catch {
      return null;
    }
  }, [projectId]);

  const reload = useCallback(async () => {
    const next = await fetchAddenda();
    if (next) setItems(next);
  }, [fetchAddenda]);

  useEffect(() => {
    let cancelled = false;
    void fetchAddenda().then((next) => {
      if (!cancelled && next) setItems(next);
    });
    return () => {
      cancelled = true;
    };
  }, [fetchAddenda]);

  const onUpload = async (file: File) => {
    setBusy(true);
    try {
      await uploadProjectSource(projectId, 'addendum', file);
      message.success('补遗已上传；与原文不一致的事实请在「项目事实」中裁决');
      await reload();
      notifyProjectFactsChanged();
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '补遗上传失败');
    } finally {
      setBusy(false);
    }
    return false;
  };

  return (
    <div className={styles.root}>
      <Space size={8} wrap>
        <Upload
          accept=".pdf,.doc,.docx,.md,.markdown,.txt"
          showUploadList={false}
          beforeUpload={onUpload}
          disabled={disabled || busy}
        >
          <Button size="small" icon={<PaperClipOutlined />} loading={busy} disabled={disabled}>
            上传补遗/澄清
          </Button>
        </Upload>
        <Typography.Text type="secondary">
          补遗通常以最新为准，但与原文冲突的事实需人工确认
        </Typography.Text>
      </Space>
      {items.length > 0 ? (
        <ul className={styles.list}>
          {items.map((s) => (
            <li key={s.id}>
              <Typography.Text ellipsis>补遗 · {s.original_name}</Typography.Text>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
