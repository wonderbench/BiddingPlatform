import { PlusOutlined } from '@ant-design/icons';
import { Upload, message } from 'antd';
import type { ReactNode } from 'react';

interface ImageUploadBoxProps {
  label?: string;
  hint?: string;
  accept?: string;
  maxSizeMb?: number;
  width?: number | string;
  height?: number | string;
  value?: string | null;
  onChange?: (url: string | null) => void;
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
  children,
}: ImageUploadBoxProps) {
  return (
    <div className="ent-upload-wrap">
      <Upload
        accept={accept}
        showUploadList={false}
        beforeUpload={(file) => {
          if (!isAccepted(file, accept)) {
            message.error(hint || '文件格式不正确');
            return false;
          }
          if (file.size > maxSizeMb * 1024 * 1024) {
            message.error(`文件需 ≤${maxSizeMb}MB`);
            return false;
          }
          const url = URL.createObjectURL(file);
          onChange?.(url);
          message.success('已选择文件');
          return false;
        }}
      >
        <div className="ent-upload-box" style={{ width, height }}>
          {value ? (
            value.startsWith('blob:') || /\.(png|jpe?g|gif|webp)$/i.test(value) ? (
              <img src={value} alt={label || '附件'} className="ent-upload-preview" />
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
