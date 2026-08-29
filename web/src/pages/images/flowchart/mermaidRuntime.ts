const FORBIDDEN = /https?:|\/\/|<\s*(?:img|image|svg)\b|xlink:href|\bclick\s+|javascript:|data:|\bimg\s*:|\bimage\s+/i;
const DIRECTIVE = /%%\s*(?:\{|init\b)|\binitialize\s*\(/i;
const HEADER = /^(?:flowchart|graph)\s+(?:TB|TD|BT|LR|RL)\b/i;
const MAX_SVG_SIDE = 4_000;
const MAX_PNG_BYTES = 8 * 1024 * 1024;

export function validateMermaidSource(source: string): string | null {
  if (source.length > 50_000) return '源码不能超过 50000 字符';
  if (/^\ufeff?\s*---(?:\s*$|\r?\n)/i.test(source)) return '不允许 YAML frontmatter';
  if (DIRECTIVE.test(source)) return '不允许配置 directive';
  if (FORBIDDEN.test(source)) return '不允许外链、HTML、图片或点击指令';
  const effective = source.replace(/^\s*%%(?!\s*\{).*$/gim, '').trim();
  if (!effective) return null;
  if (!HEADER.test(effective)) return 'F1 仅支持 flowchart/graph 与标准方向';
  const edges = effective.match(/-->|---|-\.->|==>/g) ?? [];
  if (edges.length > 120) return '流程图连线不能超过 120 条';
  const nodes = new Set<string>();
  for (const match of effective.matchAll(/(?:^|[;\s])([\p{L}\p{N}_][\p{L}\p{N}_-]*)\s*(?:\[|\(|\{)/gmu)) {
    nodes.add(match[1]);
  }
  for (const match of effective.matchAll(/([\p{L}\p{N}_][\p{L}\p{N}_-]*)\s*(?=(?:-->|---|-\.->|==>))|(?:-->|---|-\.->|==>)\s*([\p{L}\p{N}_][\p{L}\p{N}_-]*)/gu)) {
    nodes.add(match[1] || match[2]);
  }
  for (const match of effective.matchAll(/^\s*([\p{L}\p{N}_][\p{L}\p{N}_-]*)\s*(?:::{1}[\p{L}\p{N}_-]+)?\s*;?\s*$/gmu)) {
    nodes.add(match[1]);
  }
  if (nodes.size > 80) return '流程图节点不能超过 80 个';
  return null;
}

export async function renderMermaid(source: string): Promise<string> {
  const mermaid = (await import('mermaid')).default;
  mermaid.initialize({
    startOnLoad: false,
    securityLevel: 'strict',
    theme: 'neutral',
    fontFamily: '"Microsoft YaHei","Noto Sans SC",sans-serif',
    htmlLabels: false,
    maxTextSize: 50_000,
    maxEdges: 120,
    flowchart: { htmlLabels: false, useMaxWidth: true, curve: 'linear' },
  });
  const id = `diagram-${crypto.randomUUID()}`;
  const rendered = await mermaid.render(id, source);
  return rendered.svg;
}

export async function svgToPng(svg: string): Promise<Blob> {
  const viewBox = svg.match(/viewBox="(?:[-\d.]+\s+){2}([\d.]+)\s+([\d.]+)"/);
  const sourceWidth = Math.max(1, Number(viewBox?.[1] ?? 800));
  const sourceHeight = Math.max(1, Number(viewBox?.[2] ?? 600));
  if (!Number.isFinite(sourceWidth) || !Number.isFinite(sourceHeight)) {
    throw new Error('SVG 尺寸无效');
  }
  if (sourceWidth > MAX_SVG_SIDE || sourceHeight > MAX_SVG_SIDE) {
    throw new Error('流程图 SVG 宽高不能超过 4000 像素');
  }
  const normalized = svg
    .replace(/\swidth="[^"]*"/, ` width="${sourceWidth}"`)
    .replace(/<svg\b/, `<svg height="${sourceHeight}"`);
  const blob = new Blob([normalized], { type: 'image/svg+xml;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  try {
    const image = new Image();
    image.decoding = 'async';
    image.src = url;
    await image.decode();
    await document.fonts?.ready;
    const naturalWidth = Math.max(1, image.naturalWidth || sourceWidth);
    const naturalHeight = Math.max(1, image.naturalHeight || sourceHeight);
    const scale = Math.min(2, 2400 / naturalWidth, 2400 / naturalHeight, Math.sqrt(3_600_000 / (naturalWidth * naturalHeight)));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.floor(naturalWidth * scale));
    canvas.height = Math.max(1, Math.floor(naturalHeight * scale));
    const context = canvas.getContext('2d');
    if (!context) throw new Error('浏览器无法创建画布');
    // 发布物固定白底，不能跟随页面深色主题。
    context.fillStyle = '#ffffff';
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const png = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'));
    if (!png) throw new Error('PNG 生成失败');
    if (png.size > MAX_PNG_BYTES) throw new Error('PNG 不能超过 8MiB');
    return png;
  } finally {
    URL.revokeObjectURL(url);
  }
}
