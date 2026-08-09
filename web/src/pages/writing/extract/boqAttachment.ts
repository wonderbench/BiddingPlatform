const TEXT_EXT = new Set(['md', 'txt', 'csv', 'markdown']);
const EXCEL_EXT = new Set(['xlsx', 'xls']);

export type BoqAttachmentReadResult =
  | { ok: true; text: string }
  | { ok: false; reason: 'excel' | 'empty' | 'unsupported' };

export const boqAttachmentAccept = '.md,.txt,.csv,.markdown,.xlsx,.xls';

export async function readBoqAttachmentText(file: File): Promise<BoqAttachmentReadResult> {
  const ext = file.name.toLowerCase().split('.').pop() || '';
  if (EXCEL_EXT.has(ext)) {
    return { ok: false, reason: 'excel' };
  }
  if (!TEXT_EXT.has(ext)) {
    return { ok: false, reason: 'unsupported' };
  }
  const text = await file.text();
  if (!text.trim()) {
    return { ok: false, reason: 'empty' };
  }
  return { ok: true, text };
}
