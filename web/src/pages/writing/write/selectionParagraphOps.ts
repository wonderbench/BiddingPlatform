/** 按空行切分段落块（连续换行视为分隔） */
export function splitMdBlocks(md: string): string[] {
  if (!md.trim()) return [];
  return md.split(/\n{2,}/);
}

function joinMdBlocks(blocks: string[]): string {
  return blocks.join('\n\n');
}

function findBlockIndex(blocks: string[], selected: string): number {
  const needle = selected.trim();
  if (!needle) return -1;
  return blocks.findIndex((block) => block.includes(needle));
}

/** 将包含选中文本的段落块上移或下移；无法移动时返回 null */
export function moveBlockContaining(
  md: string,
  selected: string,
  direction: 'up' | 'down',
): string | null {
  const blocks = splitMdBlocks(md);
  const idx = findBlockIndex(blocks, selected);
  if (idx < 0) return null;
  const swapWith = direction === 'up' ? idx - 1 : idx + 1;
  if (swapWith < 0 || swapWith >= blocks.length) return null;
  const next = [...blocks];
  [next[idx], next[swapWith]] = [next[swapWith], next[idx]];
  return joinMdBlocks(next);
}

/** 删除包含选中文本的段落块；未找到时返回 null */
export function deleteBlockContaining(md: string, selected: string): string | null {
  const blocks = splitMdBlocks(md);
  const idx = findBlockIndex(blocks, selected);
  if (idx < 0) return null;
  const next = blocks.filter((_, i) => i !== idx);
  return joinMdBlocks(next);
}
