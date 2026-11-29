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
  const isDirect = src.startsWith('blob:') || src.startsWith('data:') || src.startsWith('http');
  // 记录拉取结果对应的 src：src 变化后旧结果自动失效，无需在 effect 里同步清空
  const [fetched, setFetched] = useState<{ src: string; url: string | null } | null>(null);
  const blobUrl = !src ? null : isDirect ? src : fetched?.src === src ? fetched.url : null;

  useEffect(() => {
    let cancelled = false;
    let created: string | null = null;
    if (!src || isDirect) return;
    void fetchAuthedBlobUrl(src)
      .then((url) => {
        if (cancelled) {
          URL.revokeObjectURL(url);
          return;
        }
        created = url;
        setFetched({ src, url });
      })
      .catch(() => {
        if (!cancelled) setFetched({ src, url: null });
      });
    return () => {
      cancelled = true;
      if (created) URL.revokeObjectURL(created);
    };
  }, [src, isDirect]);

  if (!blobUrl) {
    return <div className={className} aria-label={alt || '图片'} />;
  }
  if (preview) {
    const previewOpt = preview === true ? { mask: '查看大图' } : preview;
    return <Image src={blobUrl} alt={alt} className={className} preview={previewOpt} />;
  }
  return <img src={blobUrl} alt={alt} className={className} />;
}
