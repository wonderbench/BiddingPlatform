import { App, Form, Modal, Select } from 'antd';
import { useState } from 'react';
import { ApiError, batchEditImageTags } from '../../api/client';
import { normalizeTags, tagsError } from './imageLibraryQuery';

interface FormValues {
  add: string[];
  remove: string[];
}

/** 批量增删标签；任一图片不可写或标签超限时整体不生效。 */
export function ImageBatchTagModal({
  imageIds,
  onClose,
  onDone,
}: {
  /** 为空数组表示关闭 */
  imageIds: string[];
  onClose: () => void;
  onDone: () => void;
}) {
  const { message } = App.useApp();
  const [form] = Form.useForm<FormValues>();
  const [saving, setSaving] = useState(false);

  const submit = async () => {
    // 校验失败时表单已展示错误，吞掉 reject 避免未处理的 Promise 异常
    const values = await form.validateFields().catch(() => null);
    if (!values) return;
    const add = normalizeTags(values.add ?? []);
    const remove = normalizeTags(values.remove ?? []);
    if (add.length === 0 && remove.length === 0) {
      message.warning('请至少填写一个要添加或移除的标签');
      return;
    }
    setSaving(true);
    try {
      await batchEditImageTags({ image_ids: imageIds, add_tags: add, remove_tags: remove });
      message.success(`已更新 ${imageIds.length} 张图片的标签`);
      onDone();
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '批量编辑失败');
    } finally {
      setSaving(false);
    }
  };

  const tagRule = {
    validator: (_rule: unknown, value: string[] | undefined) => {
      const err = tagsError(normalizeTags(value ?? []));
      return err ? Promise.reject(new Error(err)) : Promise.resolve();
    },
  };

  return (
    <Modal
      title={`批量编辑标签（${imageIds.length} 张）`}
      open={imageIds.length > 0}
      onCancel={onClose}
      onOk={() => void submit()}
      confirmLoading={saving}
      okText="应用"
      destroyOnHidden
    >
      <Form form={form} layout="vertical">
        <Form.Item name="add" label="添加标签" rules={[tagRule]}>
          <Select mode="tags" tokenSeparators={[',', '，']} open={false} placeholder="回车确认" />
        </Form.Item>
        <Form.Item name="remove" label="移除标签" rules={[tagRule]}>
          <Select mode="tags" tokenSeparators={[',', '，']} open={false} placeholder="回车确认" />
        </Form.Item>
      </Form>
    </Modal>
  );
}
