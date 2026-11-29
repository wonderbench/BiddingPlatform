import { App, AutoComplete, Button, Drawer, Form, Input, Select } from 'antd';
import { useEffect } from 'react';
import { ApiError, updateGalleryImage, type GalleryImagePublic } from '../../api/client';
import { AuthImage } from '../../components/AuthImage';
import styles from './ImageLibraryMeta.module.css';
import type { GalleryImage } from './imageLibraryMappers';
import { MAX_TAG_LENGTH, normalizeTags, tagsError } from './imageLibraryQuery';
import { ImageUsagePanel } from './ImageUsagePanel';

interface FormValues {
  name: string;
  description?: string;
  category?: string;
  tags: string[];
}

/** 图片详情：元数据编辑（系统图只读）+ 使用位置。 */
export function ImageMetaDrawer({
  image,
  readOnly,
  categories,
  onClose,
  onSaved,
}: {
  image: GalleryImage | null;
  readOnly: boolean;
  categories: string[];
  onClose: () => void;
  onSaved: (row: GalleryImagePublic) => void;
}) {
  const { message } = App.useApp();
  const [form] = Form.useForm<FormValues>();

  useEffect(() => {
    if (image) {
      form.setFieldsValue({
        name: image.name,
        description: image.description ?? '',
        category: image.category ?? undefined,
        tags: image.tags,
      });
    }
  }, [image, form]);

  const save = async () => {
    if (!image) return;
    // 校验失败时表单已展示错误，吞掉 reject 避免未处理的 Promise 异常
    const values = await form.validateFields().catch(() => null);
    if (!values) return;
    try {
      const row = await updateGalleryImage(image.id, {
        name: values.name.trim(),
        description: values.description?.trim() || null,
        category: values.category?.trim() || null,
        tags: normalizeTags(values.tags),
      });
      message.success('已保存');
      onSaved(row);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '保存失败');
    }
  };

  return (
    <Drawer
      title="图片详情"
      open={image !== null}
      onClose={onClose}
      size="large"
      destroyOnHidden
      extra={
        readOnly ? null : (
          <Button type="primary" onClick={() => void save()}>
            保存
          </Button>
        )
      }
    >
      {image ? (
        <>
          <div className={styles.drawerPreview}>
            <AuthImage src={image.url} alt={image.name} />
          </div>
          <Form form={form} layout="vertical" disabled={readOnly}>
            <Form.Item
              name="name"
              label="名称"
              rules={[
                { required: true, whitespace: true, message: '请输入名称' },
                { max: 512, message: '名称最长 512 个字符' },
              ]}
            >
              <Input />
            </Form.Item>
            <Form.Item name="description" label="说明" rules={[{ max: 2000, message: '说明最长 2000 个字符' }]}>
              <Input.TextArea rows={3} showCount maxLength={2000} />
            </Form.Item>
            <Form.Item name="category" label="分类">
              <AutoComplete
                allowClear
                placeholder="选择或输入分类"
                options={categories.map((c) => ({ value: c }))}
              />
            </Form.Item>
            <Form.Item
              name="tags"
              label="标签"
              extra={`回车确认，最多 10 个，每个不超过 ${MAX_TAG_LENGTH} 字；英文自动转小写`}
              rules={[
                {
                  validator: (_rule, value: string[] | undefined) => {
                    const err = tagsError(normalizeTags(value ?? []));
                    return err ? Promise.reject(new Error(err)) : Promise.resolve();
                  },
                },
              ]}
            >
              <Select mode="tags" tokenSeparators={[',', '，']} open={false} placeholder="添加标签" />
            </Form.Item>
          </Form>
          <ImageUsagePanel imageId={image.id} />
        </>
      ) : null}
    </Drawer>
  );
}
