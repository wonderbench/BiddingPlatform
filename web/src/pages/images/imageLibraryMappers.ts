import dayjs from 'dayjs';
import type { GalleryImagePublic, GalleryPublic } from '../../api/client';

export interface ImageGallery {
  id: string;
  name: string;
  scope: 'user' | 'system';
  ownerName: string;
  createdAt: string;
}

export interface GalleryImage {
  id: string;
  galleryId: string;
  name: string;
  url: string;
  size: string;
  category: string | null;
  description: string | null;
  tags: string[];
  usageCount: number;
  createdAt: string;
  status: 'ready' | 'parsing' | 'failed';
}

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function mapGallery(row: GalleryPublic): ImageGallery {
  const nick =
    row.scope === 'system'
      ? '系统'
      : row.owner_nickname?.trim() || '用';
  return {
    id: row.id,
    name: row.name,
    scope: row.scope,
    ownerName: nick.slice(0, 1),
    createdAt: dayjs(row.created_at).format('YYYY-MM-DD HH:mm:ss'),
  };
}

export function mapImage(row: GalleryImagePublic): GalleryImage {
  return {
    id: row.id,
    galleryId: row.gallery_id,
    name: row.name,
    url: row.url,
    size: formatSize(row.size),
    category: row.category,
    description: row.description,
    tags: row.tags,
    usageCount: row.usage_count,
    createdAt: dayjs(row.created_at).format('YYYY-MM-DD HH:mm:ss'),
    status: row.status === 'failed' ? 'failed' : 'ready',
  };
}
