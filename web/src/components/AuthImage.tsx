import { useEffect, useState } from 'react';
import { fetchAuthedBlobUrl } from '../api/client';

type Props = {
  src: string;
  alt?: string;
  className?: string;
};

/** 对需鉴权的图片 URL（/api/v1/...）用 Bearer 拉取后展示。 */
export function AuthImage({ src, alt, className }: Props) {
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
  return <img src={blobUrl} alt={alt} className={className} />;
}
