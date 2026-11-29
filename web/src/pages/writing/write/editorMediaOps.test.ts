import { describe, expect, it } from 'vitest';
import { extractImageKeywords } from './editorMediaOps';

describe('extractImageKeywords', () => {
  it('标题中的方括号不进入关键词', () => {
    const kws = extractImageKeywords('[隧道施工]工艺', '');
    expect(kws).toContain('隧道施工 工艺');
    expect(kws.some((k) => k.includes('[') || k.includes(']'))).toBe(false);
  });

  it('正文补词时剔除 Markdown 符号与方括号', () => {
    const kws = extractImageKeywords('', '段落 [防水层施工] `盾构掘进` **监测方案**');
    expect(kws).toEqual(expect.arrayContaining(['防水层施工', '盾构掘进', '监测方案']));
  });
});
