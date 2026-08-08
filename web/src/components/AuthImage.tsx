import { Image } from 'antd';
import { useEffect, useState, type ReactNode } from 'react';
import { fetchAuthedBlobUrl } from '../api/client';

type Props = {
  src: string;
  alt?: string;
  className?: string;
  /** 启用 Ant Design 大图预览（独立弹出层） */
  preview?: boolean | { mask?: ReactNode };
};

/** 对需鉴权的图片 URL（/api/v1/...）用 Bearer 拉取后展示。 */
export function AuthImage({ src, alt, className, preview }: Props) {
  const [blobUrl, setBlobUrl] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let created: string | null = null;
    if (!src) {
      setBlobUrl(null);
      return;
    }
    if (src.startsWith('blob:') || src.startsWith('data:') || src.startsWith('http')) {
      setBlobUrl(src);
      return;
    }
    void fetchAuthedBlobUrl(src)
      .then((url) => {
        if (cancelled) {
          URL.revokeObjectURL(url);
          return;
        }
        created = url;
        setBlobUrl(url);
      })
      .catch(() => {
        if (!cancelled) setBlobUrl(null);
      });
    return () => {
      cancelled = true;
      if (created) URL.revokeObjectURL(created);
    };
  }, [src]);

  if (!blobUrl) {
    return <div className={className} aria-label={alt || '图片'} />;
  }
  if (preview) {
    const previewOpt = preview === true ? { mask: '查看大图' } : preview;
    return <Image src={blobUrl} alt={alt} className={className} preview={previewOpt} />;
  }
  return <img src={blobUrl} alt={alt} className={className} />;
}
