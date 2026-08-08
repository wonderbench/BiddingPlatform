/** 从标题/正文粗提插图关键词（前端启发式，非 LLM） */
export function extractImageKeywords(title: string, content: string, limit = 16): string[] {
  const seeds: string[] = [];
  const push = (raw: string) => {
    const t = raw.replace(/[#>*_`|\[\](){}！？。，、；：""'']/g, ' ').trim();
    if (t.length >= 2 && t.length <= 16) seeds.push(t);
  };
  push(title);
  for (const part of title.split(/[、，,/／\s]+/)) push(part);
  for (const line of content.split('\n')) {
    const h = line.match(/^#{1,3}\s+(.+)$/);
    if (h) push(h[1]);
  }
  // 正文里再补短中文词，避免空列表
  if (seeds.length < 4) {
    const text = content
      .replace(/```[\s\S]*?```/g, ' ')
      .replace(/!\[[^\]]*]\([^)]*\)/g, ' ')
      .replace(/[#>*_`|\[\](){}]/g, ' ');
    for (const w of text.match(/[\u4e00-\u9fff]{2,8}/g) ?? []) push(w);
  }
  const seen = new Set<string>();
  const out: string[] = [];
  for (const w of seeds) {
    if (seen.has(w)) continue;
    seen.add(w);
    out.push(w);
    if (out.length >= limit) break;
  }
  return out;
}

/** 清除 Markdown 图片与表格块 */
export function stripMarkdownMedia(md: string): string {
  const noImgs = md.replace(/!\[[^\]]*]\([^)]*\)\s*/g, '');
  const lines = noImgs.split('\n');
  const out: string[] = [];
  let inTable = false;
  for (const line of lines) {
    const trimmed = line.trim();
    const isTableRow = /^\|.*\|$/.test(trimmed) || /^\|?[\s:-]+\|[\s|:-]+$/.test(trimmed);
    if (isTableRow) {
      inTable = true;
      continue;
    }
    if (inTable && trimmed === '') {
      inTable = false;
      continue;
    }
    inTable = false;
    out.push(line);
  }
  return out.join('\n').replace(/\n{3,}/g, '\n\n').trim();
}

export function markdownTableTemplate(rows = 2, cols = 3): string {
  const safeCols = Math.min(8, Math.max(2, Math.floor(cols)));
  const safeRows = Math.min(20, Math.max(1, Math.floor(rows)));
  const header = `| ${Array.from({ length: safeCols }, (_, i) => `列${i + 1}`).join(' | ')} |`;
  const sep = `| ${Array.from({ length: safeCols }, () => '---').join(' | ')} |`;
  const body = Array.from({ length: safeRows }, () =>
    `| ${Array.from({ length: safeCols }, () => ' ').join(' | ')} |`,
  );
  return ['', header, sep, ...body, ''].join('\n');
}
