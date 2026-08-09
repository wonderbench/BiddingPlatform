/** 评分项前端形状，与后端 ScoreItem 对齐。 */

export type ScoreItem = {
  id: string;
  name: string;
  points?: number | string | null;
  detail?: string;
  source?: string;
  confidence?: number | null;
  section?: string | null;
  category?: 'quote' | 'business' | 'tech' | 'other' | string | null;
};

function shortId(): string {
  return Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);
}

/** 从自由文本（演示种子/旧 blob）拆成逐项。 */
export function parseScoreTextToItems(text: string): ScoreItem[] {
  const raw = text.trim();
  if (!raw) return [];

  // 按「第N项」或空行分段
  const chunks = raw
    .split(/(?=第\s*\d+\s*项)|(?:\n{2,})/)
    .map((s) => s.trim())
    .filter(Boolean);

  const parts = chunks.length > 0 ? chunks : [raw];
  return parts.map((chunk) => {
    const first = chunk.split('\n')[0]?.trim() || chunk;
    const pts = first.match(/[（(]\s*(\d+(?:\.\d+)?)\s*分/);
    const name = first.replace(/[（(]\s*\d+(?:\.\d+)?\s*分\s*[）)]/, '').trim() || first.slice(0, 80);
    return {
      id: shortId(),
      name,
      points: pts ? Number(pts[1]) : null,
      detail: chunk,
      source: 'manual',
    };
  });
}

export function coerceScoreItems(raw: unknown): ScoreItem[] {
  if (!Array.isArray(raw)) {
    if (typeof raw === 'string' && raw.trim()) return parseScoreTextToItems(raw);
    return [];
  }
  const out: ScoreItem[] = [];
  for (const entry of raw) {
    if (typeof entry === 'string') {
      out.push(...parseScoreTextToItems(entry));
      continue;
    }
    if (!entry || typeof entry !== 'object') continue;
    const obj = entry as Record<string, unknown>;
    const detail = String(obj.detail ?? obj.text ?? '').trim();
    let name = String(obj.name ?? obj.title ?? '').trim();
    if (!name && detail) {
      name = detail.split('\n')[0]?.trim().slice(0, 120) || '未命名评分项';
    }
    if (!name && !detail) continue;
    out.push({
      id: String(obj.id ?? shortId()),
      name: name || '未命名评分项',
      points: (obj.points as number | string | null | undefined) ?? (obj.score as number | string | null | undefined) ?? null,
      detail,
      source: String(obj.source ?? 'manual'),
      confidence: typeof obj.confidence === 'number' ? obj.confidence : null,
      section: obj.section != null ? String(obj.section) : null,
      category: obj.category != null ? String(obj.category) : null,
    });
  }
  return out;
}

export function formatScoreItemsText(items: ScoreItem[]): string {
  if (!items.length) return '';
  return items
    .map((it) => {
      const pts = it.points != null && it.points !== '' ? `（${it.points}分）` : '';
      const head = `${it.name}${pts}`;
      const detail = (it.detail || '').trim();
      if (detail && detail !== it.name && !detail.startsWith(it.name)) {
        return `${head}\n${detail}`;
      }
      if (detail && detail !== head) return detail;
      return head;
    })
    .join('\n\n');
}

export function emptyScoreItem(): ScoreItem {
  return { id: shortId(), name: '', points: null, detail: '', source: 'manual' };
}
