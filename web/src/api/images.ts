/** API：images 域（由 client.ts 桶文件统一再导出）。 */

import type {
  DiagramProjectDetail as DiagramProjectDetailGenerated,
  DiagramProjectListItem as DiagramProjectListItemGenerated,
  DiagramProjectListPublic as DiagramProjectListPublicGenerated,
  DiagramPublishResult as DiagramPublishResultGenerated,
  DiagramSourceSaveResult as DiagramSourceSaveResultGenerated,
  GalleryImageBatchTagsRequest as GalleryImageBatchTagsRequestGenerated,
  GalleryImageListPublic as GalleryImageListPublicGenerated,
  GalleryImagePublic as GalleryImagePublicGenerated,
  GalleryImageUpdateRequest as GalleryImageUpdateRequestGenerated,
  GalleryPublic as GalleryPublicGenerated,
  ImageFacetsPublic as ImageFacetsPublicGenerated,
  ImageReferencePublic as ImageReferencePublicGenerated,
} from './generated/models';
import { apiMultipart, apiRequest } from './request';

export type GalleryPublic = GalleryPublicGenerated;

export type GalleryImagePublic = GalleryImagePublicGenerated;

export type GalleryImageListPublic = GalleryImageListPublicGenerated;

export type GalleryImageUpdateRequest = GalleryImageUpdateRequestGenerated;

export type GalleryImageBatchTagsRequest = GalleryImageBatchTagsRequestGenerated;

export type ImageFacetsPublic = ImageFacetsPublicGenerated;

export type ImageReferencePublic = ImageReferencePublicGenerated;

export type DiagramProjectDetail = DiagramProjectDetailGenerated;

export type DiagramProjectListItem = DiagramProjectListItemGenerated;

export type DiagramProjectListPublic = DiagramProjectListPublicGenerated;

export type DiagramSourceSaveResult = DiagramSourceSaveResultGenerated;

export type DiagramPublishResult = DiagramPublishResultGenerated;

export function listGalleries(): Promise<GalleryPublic[]> {
  return apiRequest<GalleryPublic[]>('/images/galleries');
}

export function searchGalleryImages(params: {
  q?: string;
  tag?: string;
  limit?: number;
}): Promise<GalleryImagePublic[]> {
  const query = new URLSearchParams();
  if (params.q?.trim()) query.set('q', params.q.trim());
  if (params.tag) query.set('tag', params.tag);
  query.set('limit', String(params.limit ?? 24));
  return apiRequest<GalleryImagePublic[]>(`/images/search?${query.toString()}`);
}

export function queryGalleryImages(
  params: Record<string, string>,
): Promise<GalleryImageListPublic> {
  return apiRequest<GalleryImageListPublic>(
    `/images/images?${new URLSearchParams(params).toString()}`,
  );
}

export function getImageFacets(): Promise<ImageFacetsPublic> {
  return apiRequest<ImageFacetsPublic>('/images/facets');
}

export function updateGalleryImage(
  imageId: string,
  payload: GalleryImageUpdateRequest,
): Promise<GalleryImagePublic> {
  return apiRequest<GalleryImagePublic>(`/images/images/${imageId}`, {
    method: 'PATCH',
    body: payload,
  });
}

export function batchEditImageTags(
  payload: GalleryImageBatchTagsRequest,
): Promise<GalleryImagePublic[]> {
  return apiRequest<GalleryImagePublic[]>('/images/images/batch-tags', {
    method: 'POST',
    body: payload,
  });
}

export function listImageUsage(imageId: string): Promise<{ items: ImageReferencePublic[] }> {
  return apiRequest<{ items: ImageReferencePublic[] }>(`/images/images/${imageId}/references`);
}

export function createGallery(payload: { name: string }): Promise<GalleryPublic> {
  return apiRequest<GalleryPublic>('/images/galleries', { method: 'POST', body: payload });
}

export function updateGallery(id: string, payload: { name: string }): Promise<GalleryPublic> {
  return apiRequest<GalleryPublic>(`/images/galleries/${id}`, {
    method: 'PATCH',
    body: payload,
  });
}

export function deleteGallery(id: string): Promise<null> {
  return apiRequest<null>(`/images/galleries/${id}`, { method: 'DELETE' });
}

export function listGalleryImages(
  galleryId: string,
  params?: { q?: string; category?: string },
): Promise<GalleryImagePublic[]> {
  const query = new URLSearchParams();
  if (params?.q?.trim()) query.set('q', params.q.trim());
  if (params?.category?.trim()) query.set('category', params.category.trim());
  const suffix = query.size > 0 ? `?${query.toString()}` : '';
  return apiRequest<GalleryImagePublic[]>(`/images/galleries/${galleryId}/images${suffix}`);
}

export function uploadGalleryImage(galleryId: string, file: File): Promise<GalleryImagePublic> {
  const form = new FormData();
  form.append('file', file);
  return apiMultipart<GalleryImagePublic>(`/images/galleries/${galleryId}/images`, form);
}

export function deleteGalleryImage(imageId: string): Promise<null> {
  return apiRequest<null>(`/images/images/${imageId}`, { method: 'DELETE' });
}

export function listDiagrams(limit = 50, offset = 0): Promise<DiagramProjectListPublic> {
  return apiRequest<DiagramProjectListPublic>(`/images/diagram-projects?limit=${limit}&offset=${offset}`);
}

export function createDiagram(name: string): Promise<DiagramProjectDetail> {
  return apiRequest<DiagramProjectDetail>('/images/diagram-projects', {
    method: 'POST',
    body: { name },
  });
}

export function getDiagram(projectId: string): Promise<DiagramProjectDetail> {
  return apiRequest<DiagramProjectDetail>(`/images/diagram-projects/${projectId}`);
}

export function renameDiagram(projectId: string, name: string): Promise<DiagramProjectListItem> {
  return apiRequest<DiagramProjectListItem>(`/images/diagram-projects/${projectId}`, {
    method: 'PATCH',
    body: { name },
  });
}

export function deleteDiagram(projectId: string): Promise<null> {
  return apiRequest<null>(`/images/diagram-projects/${projectId}`, { method: 'DELETE' });
}

export function saveDiagramSource(
  projectId: string,
  source: string,
  expectedVersion: number,
): Promise<DiagramSourceSaveResult> {
  return apiRequest<DiagramSourceSaveResult>(`/images/diagram-projects/${projectId}/source`, {
    method: 'PUT',
    body: { source, expected_version: expectedVersion },
  });
}

export function publishDiagram(
  projectId: string,
  payload: {
    galleryId: string;
    expectedSourceVersion: number;
    expectedPublishVersion: number;
    expectedContentVersion: number;
    png: Blob;
    idempotencyKey: string;
  },
): Promise<DiagramPublishResult> {
  const form = new FormData();
  form.append('gallery_id', payload.galleryId);
  form.append('expected_source_version', String(payload.expectedSourceVersion));
  form.append('expected_publish_version', String(payload.expectedPublishVersion));
  form.append('expected_content_version', String(payload.expectedContentVersion));
  form.append('file', payload.png, 'diagram.png');
  return apiMultipart<DiagramPublishResult>(`/images/diagram-projects/${projectId}/publish`, form, {
    'Idempotency-Key': payload.idempotencyKey,
  });
}
