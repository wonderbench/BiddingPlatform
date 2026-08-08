import { PlusOutlined } from '@ant-design/icons';
import { Upload, message } from 'antd';
import type { ReactNode } from 'react';
import { useState } from 'react';
import { ApiError, uploadEnterpriseAsset } from '../../../api/client';
import { AuthImage } from '../../../components/AuthImage';

interface ImageUploadBoxProps {
  label?: string;
  hint?: string;
  accept?: string;
  maxSizeMb?: number;
  width?: number | string;
  height?: number | string;
  value?: string | null;
  onChange?: (url: string | null) => void;
  /** 后端 asset field，默认 attachment */
  field?: string;
  children?: ReactNode;
}

function isAccepted(file: File, accept: string) {
  const tokens = accept.split(',').map((s) => s.trim().toLowerCase());
  const name = file.name.toLowerCase();
  const type = file.type.toLowerCase();
  return tokens.some((a) => {
    if (!a) return true;
    if (a.startsWith('.')) return name.endsWith(a);
    if (a.endsWith('/*')) return type.startsWith(a.replace('/*', '/'));
    if (a.includes('/')) {
      if (a === 'image/jpg') return type === 'image/jpeg';
      return type === a;
    }
    return name.endsWith(`.${a.replace(/^\./, '')}`);
  });
}

export function ImageUploadBox({
  label,
  hint = '只能上传jpg/jpeg/png文件',
  accept = 'image/jpeg,image/jpg,image/png,.jpg,.jpeg,.png',
  maxSizeMb = 10,
  width = 120,
  height = 120,
  value,
  onChange,
  field = 'attachment',
  children,
}: ImageUploadBoxProps) {
  const [uploading, setUploading] = useState(false);

  return (
    <div className="ent-upload-wrap">
      <Upload
        accept={accept}
        showUploadList={false}
        disabled={uploading}
        beforeUpload={async (file) => {
          if (!isAccepted(file, accept)) {
            message.error(hint || '文件格式不正确');
            return false;
          }
          if (file.size > maxSizeMb * 1024 * 1024) {
            message.error(`文件需 ≤${maxSizeMb}MB`);
            return false;
          }
          setUploading(true);
          try {
            const uploaded = await uploadEnterpriseAsset(file, field);
            onChange?.(uploaded.url);
            message.success('上传成功');
          } catch (err) {
            const msg = err instanceof ApiError ? err.message : '上传失败';
            message.error(msg);
          } finally {
            setUploading(false);
          }
          return false;
        }}
      >
        <div className="ent-upload-box" style={{ width, height }}>
          {value ? (
            value.startsWith('blob:') ||
            value.startsWith('/') ||
            value.startsWith('http') ||
            /\.(png|jpe?g|gif|webp|pdf)$/i.test(value) ? (
              /\.pdf$/i.test(value) ? (
                <div className="ent-upload-placeholder">
                  <span>已上传 PDF</span>
                </div>
              ) : (
                // 企业附件下载需 Bearer，不可用原生 img 直链
                <AuthImage src={value} alt={label || '附件'} className="ent-upload-preview" />
              )
            ) : (
              <div className="ent-upload-placeholder">
                <span>已上传</span>
              </div>
            )
          ) : (
            children ?? (
              <>
                <div className="ent-upload-plus">
                  <PlusOutlined />
                </div>
                {label ? <span className="ent-upload-label">{label}</span> : null}
              </>
            )
          )}
        </div>
      </Upload>
      {hint ? <div className="ent-upload-hint">{hint}</div> : null}
    </div>
  );
}
