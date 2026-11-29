import { ReloadOutlined } from '@ant-design/icons';
import { Button, Empty, Input, Modal, Select, message } from 'antd';
import { useCallback, useMemo, useState } from 'react';
import { useResetKey } from '../hooks/useResetKey';
import {
  ApiError,
  applyOutlineDirectionPreview,
  listOutlineDirections,
  previewOutlineDirectionChapter,
  regenerateOutlineDirection,
  updateOutlineDirection,
  waitJobTerminal,
  type OutlineDirectionPublic,
  type OutlineTreePublic,
} from '../api/client';

const STYLE_OPTS = [
  { value: '通用', label: '通用型' },
  { value: '简洁', label: '简洁型' },
  { value: '专业', label: '专业型' },
  { value: '拆解', label: '拆解型' },
  { value: '承诺', label: '承诺型' },
];

const LEVEL_OPTS = [3, 4, 5, 6, 7].map((n) => ({ value: n, label: `${n}级` }));

/** 流式落库轮询间隔：与规划页同量级，保证弹窗首字可见 */
const STREAM_POLL_MS = 300;

type PreviewItem = { title: string; level: number };

function parsePreviewJson(raw: string | null | undefined): PreviewItem[] {
  if (!raw?.trim()) return [];
  try {
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (x): x is PreviewItem =>
        x != null &&
        typeof x === 'object' &&
        typeof (x as PreviewItem).title === 'string' &&
        typeof (x as PreviewItem).level === 'number',
    );
  } catch {
    return [];
  }
}

type Props = {
  open: boolean;
  projectId: string;
  direction: OutlineDirectionPublic | null;
  onCancel: () => void;
  onApplied: (direction: OutlineDirectionPublic, outline?: OutlineTreePublic) => void;
};

export function DirectionEditModal(props: Props) {
  const key = useResetKey(props.direction !== null, [props.direction]);
  return <DirectionEditModalContent key={key} {...props} />;
}

function DirectionEditModalContent({ open, projectId, direction, onCancel, onApplied }: Props) {
  // 外层以 key 在 direction 切换时重挂载，初值即重置结果
  const [title, setTitle] = useState(direction?.title ?? '');
  const [contentMd, setContentMd] = useState(direction?.content_md ?? '');
  const [catalogStyle, setCatalogStyle] = useState(direction?.catalog_style?.trim() || '通用');
  const [catalogLevel, setCatalogLevel] = useState(direction?.catalog_level ?? 5);
  const [extraRequire, setExtraRequire] = useState(direction?.extra_require ?? '');
  const [previewJson, setPreviewJson] = useState<string | null>(direction?.preview_json ?? null);
  const [regenLoading, setRegenLoading] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [confirmLoading, setConfirmLoading] = useState(false);

  const previewItems = useMemo(() => parsePreviewJson(previewJson), [previewJson]);

  const reloadDirectionFields = useCallback(async () => {
    if (!projectId || !direction) return null;
    const data = await listOutlineDirections(projectId);
    return data.items.find((d) => d.id === direction.id) ?? null;
  }, [projectId, direction]);

  /** Job 进行中轮询方向行，把流式落库的 content / preview 刷到弹窗 */
  const pollWhileJob = useCallback(
    (mode: 'content' | 'preview') => {
      const tick = async () => {
        try {
          const found = await reloadDirectionFields();
          if (!found) return;
          if (mode === 'content') {
            setContentMd(found.content_md);
          } else {
            setPreviewJson(found.preview_json ?? null);
          }
        } catch {
          /* 轮询失败忽略，终态仍靠 Job */
        }
      };
      void tick();
      return window.setInterval(() => void tick(), STREAM_POLL_MS);
    },
    [reloadDirectionFields],
  );

  const onRegenerate = async () => {
    if (!projectId || !direction) return;
    setRegenLoading(true);
    const previousContent = contentMd;
    let timer: number | undefined;
    try {
      const { job_id } = await regenerateOutlineDirection(projectId, direction.id);
      // 仅入队成功后清空，失败保留原文
      setContentMd('');
      timer = pollWhileJob('content');
      const job = await waitJobTerminal(job_id);
      if (job.status === 'failed') {
        setContentMd(previousContent);
        message.error(job.error || '重新生成失败');
        return;
      }
      const found = await reloadDirectionFields();
      if (found) {
        setContentMd(found.content_md);
        setPreviewJson(found.preview_json ?? null);
      }
      message.success('编写方向已重新生成');
    } catch (err) {
      setContentMd(previousContent);
      const msg = err instanceof ApiError ? err.message : '重新生成失败';
      message.error(msg);
    } finally {
      if (timer != null) window.clearInterval(timer);
      setRegenLoading(false);
    }
  };

  const onPreview = async () => {
    if (!projectId || !direction) return;
    setPreviewLoading(true);
    const previousPreview = previewJson;
    let timer: number | undefined;
    try {
      const { job_id } = await previewOutlineDirectionChapter(projectId, direction.id, {
        catalog_style: catalogStyle,
        catalog_level: catalogLevel,
        extra_require: extraRequire.trim() || undefined,
      });
      // 仅入队成功后清空预览，失败保留原预览
      setPreviewJson('[]');
      timer = pollWhileJob('preview');
      const job = await waitJobTerminal(job_id);
      if (job.status === 'failed') {
        setPreviewJson(previousPreview);
        message.error(job.error || '目录预览生成失败');
        return;
      }
      const found = await reloadDirectionFields();
      if (found) {
        setPreviewJson(found.preview_json ?? null);
      }
      message.success('章目录预览已生成');
    } catch (err) {
      setPreviewJson(previousPreview);
      const msg = err instanceof ApiError ? err.message : '目录预览生成失败';
      message.error(msg);
    } finally {
      if (timer != null) window.clearInterval(timer);
      setPreviewLoading(false);
    }
  };

  const onConfirm = async () => {
    if (!projectId || !direction) return;
    const trimmedTitle = title.trim();
    if (!trimmedTitle) {
      message.warning('请填写章节标题');
      return;
    }
    setConfirmLoading(true);
    try {
      const payload = {
        title: trimmedTitle,
        content_md: contentMd,
        catalog_style: catalogStyle,
        catalog_level: catalogLevel,
        extra_require: extraRequire.trim() || undefined,
      };
      const hasPreview = parsePreviewJson(previewJson).length > 0;
      if (hasPreview) {
        const result = await applyOutlineDirectionPreview(projectId, direction.id, payload);
        onApplied(result.direction, result.outline);
      } else {
        const updated = await updateOutlineDirection(projectId, direction.id, payload);
        onApplied(updated);
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '更新失败';
      message.error(msg);
    } finally {
      setConfirmLoading(false);
    }
  };

  return (
    <Modal
      title="修改目录编写方向"
      open={open}
      width={960}
      centered
      destroyOnClose
      maskClosable={false}
      onCancel={onCancel}
      rootClassName="direction-edit-modal-root"
      footer={[
        <Button key="cancel" onClick={onCancel} disabled={confirmLoading}>
          取消
        </Button>,
        <Button key="ok" type="primary" loading={confirmLoading} onClick={() => void onConfirm()}>
          确认更新
        </Button>,
      ]}
    >
      <div className="direction-edit-modal">
        <div className="direction-edit-modal-left">
          <div className="direction-edit-modal-field">
            <label className="direction-edit-modal-label">章节标题</label>
            <Input
              value={title}
              maxLength={100}
              showCount
              onChange={(e) => setTitle(e.target.value)}
              disabled={regenLoading || previewLoading || confirmLoading}
            />
          </div>

          <div className="direction-edit-modal-field direction-edit-modal-field-grow">
            <div className="direction-edit-modal-label-row">
              <label className="direction-edit-modal-label">目录编写方向</label>
              <Button
                type="link"
                size="small"
                className="direction-edit-modal-regen"
                icon={<ReloadOutlined />}
                loading={regenLoading}
                disabled={previewLoading || confirmLoading}
                onClick={() => void onRegenerate()}
              >
                重新生成
              </Button>
            </div>
            <Input.TextArea
              value={contentMd}
              className="direction-edit-modal-direction-textarea"
              onChange={(e) => setContentMd(e.target.value)}
              disabled={regenLoading || previewLoading || confirmLoading}
            />
          </div>

          <div className="direction-edit-modal-row">
            <div className="direction-edit-modal-field direction-edit-modal-field-inline">
              <label className="direction-edit-modal-label">标题风格</label>
              <Select
                value={catalogStyle}
                options={STYLE_OPTS}
                style={{ width: '100%' }}
                onChange={setCatalogStyle}
                disabled={regenLoading || previewLoading || confirmLoading}
              />
            </div>
            <div className="direction-edit-modal-field direction-edit-modal-field-inline">
              <label className="direction-edit-modal-label">目录层级要求</label>
              <Select
                value={catalogLevel}
                options={LEVEL_OPTS}
                style={{ width: '100%' }}
                onChange={setCatalogLevel}
                disabled={regenLoading || previewLoading || confirmLoading}
              />
            </div>
          </div>

          <div className="direction-edit-modal-field direction-edit-modal-field-require">
            <label className="direction-edit-modal-label">目录编写要求</label>
            <Input.TextArea
              value={extraRequire}
              maxLength={2000}
              showCount
              rows={4}
              placeholder="请输入本章节目录生成的补充要求"
              onChange={(e) => setExtraRequire(e.target.value)}
              disabled={regenLoading || previewLoading || confirmLoading}
            />
          </div>

          <div className="direction-edit-modal-left-actions">
            <Button
              type="primary"
              loading={previewLoading}
              disabled={regenLoading || confirmLoading}
              onClick={() => void onPreview()}
            >
              生成目录
            </Button>
          </div>
        </div>

        <div className="direction-edit-modal-right">
          <div className="direction-edit-modal-preview-title">章目录预览</div>
          <div className="direction-edit-modal-preview-body">
            {previewItems.length > 0 ? (
              <ul className="direction-edit-modal-preview-list">
                {previewItems.map((item, idx) => (
                  <li
                    key={`${item.level}-${idx}-${item.title}`}
                    className="direction-edit-modal-preview-item"
                    style={{ paddingLeft: `${(item.level - 1) * 16}px` }}
                  >
                    {item.title}
                  </li>
                ))}
              </ul>
            ) : (
              <div className="direction-edit-modal-preview-empty">
                <Empty
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description={
                    previewLoading
                      ? '目录生成中，节点将陆续出现…'
                      : '点击生成目录后预览生成的目录'
                  }
                />
              </div>
            )}
          </div>
        </div>
      </div>
    </Modal>
  );
}
