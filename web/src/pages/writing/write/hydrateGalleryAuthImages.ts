/** Vditor IR 内联图库鉴权图：Bearer 拉 blob 仅用于显示，不写回 Markdown。 */

import { ApiError, fetchAuthedBlobUrl } from '../../../api/client';

const GALLERY_FILE_SRC_RE = /\/api\/v1\/images\/images\/[^/]+\/file(?:\?.*)?$/;
const BLOB_IN_MD_RE = /!\[[^\]]*]\((blob:[^)]+)\)/g;

export function isGalleryAuthImageSrc(src: string | null | undefined): boolean {
  if (!src) return false;
  if (src.startsWith('blob:') || src.startsWith('data:')) return false;
  try {
    if (src.startsWith('http://') || src.startsWith('https://')) {
      const path = new URL(src).pathname;
      return GALLERY_FILE_SRC_RE.test(path);
    }
  } catch {
    return false;
  }
  return GALLERY_FILE_SRC_RE.test(src);
}

function statusHint(status: number): string {
  if (status === 401) return '登录失效';
  if (status === 403) return '无权限';
  if (status === 404) return '图片已删除';
  return '图片加载失败';
}

/** 防止 Vditor 把显示用 blob URL 序列化进 Markdown。 */
export function sanitizeGalleryBlobMarkdown(md: string, root: HTMLElement): string {
  const blobToAuth = new Map<string, string>();
  root.querySelectorAll<HTMLImageElement>('img[data-gallery-auth-src]').forEach((img) => {
    const auth = img.getAttribute('data-gallery-auth-src');
    const src = img.getAttribute('src') || img.src;
    if (auth && src.startsWith('blob:')) {
      blobToAuth.set(src, auth);
    }
  });
  if (!blobToAuth.size) return md;
  return md.replace(BLOB_IN_MD_RE, (full, blobUrl: string) => {
    const auth = blobToAuth.get(blobUrl);
    if (!auth) return full;
    return full.replace(blobUrl, auth);
  });
}

/**
 * 扫描编辑器 DOM 中的图库鉴权 img，用 Bearer 换成 blob URL 显示。
 * 返回 revoke 函数；切章 / 卸载时调用。
 */
export function hydrateGalleryAuthImages(root: HTMLElement): () => void {
  const blobByAuthSrc = new Map<string, string>();
  const inFlight = new Map<string, Promise<void>>();
  let cancelled = false;

  const revokeAll = () => {
    cancelled = true;
    for (const url of blobByAuthSrc.values()) {
      URL.revokeObjectURL(url);
    }
    blobByAuthSrc.clear();
    inFlight.clear();
  };

  const markBroken = (img: HTMLImageElement, hint: string) => {
    img.removeAttribute('src');
    img.alt = hint;
    img.title = hint;
    img.setAttribute('data-gallery-auth-error', hint);
    img.classList.add('gallery-auth-broken');
  };

  const hydrateOne = (img: HTMLImageElement) => {
    const rawSrc = img.getAttribute('src') || '';
    if (!isGalleryAuthImageSrc(rawSrc)) return;
    const authSrc = rawSrc;
    img.setAttribute('data-gallery-auth-src', authSrc);

    const existing = blobByAuthSrc.get(authSrc);
    if (existing) {
      if (img.src !== existing) img.src = existing;
      return;
    }

    let pending = inFlight.get(authSrc);
    if (!pending) {
      pending = fetchAuthedBlobUrl(authSrc)
        .then((blobUrl) => {
          if (cancelled) {
            URL.revokeObjectURL(blobUrl);
            return;
          }
          const prev = blobByAuthSrc.get(authSrc);
          if (prev && prev !== blobUrl) URL.revokeObjectURL(prev);
          blobByAuthSrc.set(authSrc, blobUrl);
          root
            .querySelectorAll<HTMLImageElement>('img[data-gallery-auth-src]')
            .forEach((node) => {
              if (node.getAttribute('data-gallery-auth-src') === authSrc) {
                node.src = blobUrl;
                node.removeAttribute('data-gallery-auth-error');
                node.classList.remove('gallery-auth-broken');
              }
            });
        })
        .catch((err: unknown) => {
          if (cancelled) return;
          const status = err instanceof ApiError ? err.status : 0;
          const hint = statusHint(status);
          root
            .querySelectorAll<HTMLImageElement>('img[data-gallery-auth-src]')
            .forEach((node) => {
              if (node.getAttribute('data-gallery-auth-src') === authSrc) {
                markBroken(node, hint);
              }
            });
        })
        .finally(() => {
          inFlight.delete(authSrc);
        });
      inFlight.set(authSrc, pending);
    }
  };

  const scan = () => {
    if (cancelled) return;
    const imgs = root.querySelectorAll('img');
    imgs.forEach((img) => {
      const attrSrc = img.getAttribute('src') || '';
      if (isGalleryAuthImageSrc(attrSrc)) {
        hydrateOne(img);
        return;
      }
      const stored = img.getAttribute('data-gallery-auth-src');
      if (stored && (attrSrc.startsWith('blob:') || !attrSrc)) {
        const blob = blobByAuthSrc.get(stored);
        if (blob && img.src !== blob) img.src = blob;
      }
    });

    const live = new Set<string>();
    root.querySelectorAll('img[data-gallery-auth-src]').forEach((img) => {
      const key = img.getAttribute('data-gallery-auth-src');
      if (key) live.add(key);
    });
    for (const [authSrc, blobUrl] of [...blobByAuthSrc.entries()]) {
      if (!live.has(authSrc)) {
        URL.revokeObjectURL(blobUrl);
        blobByAuthSrc.delete(authSrc);
      }
    }
  };

  scan();
  const observer = new MutationObserver(() => {
    window.requestAnimationFrame(scan);
  });
  observer.observe(root, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ['src'],
  });

  return () => {
    observer.disconnect();
    revokeAll();
  };
}
