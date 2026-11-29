import { describe, expect, it } from 'vitest';
import { extractCoverageCues } from './scoreResponseScan';

describe('extractCoverageCues', () => {
  it('按中英文标点与方括号切分细则', () => {
    const cues = extractCoverageCues({
      id: '1',
      name: '施工组织',
      detail: '进度计划[关键线路]、质量保证体系|安全文明施工',
    });
    expect(cues).toEqual(
      expect.arrayContaining(['施工组织', '进度计划', '关键线路', '质量保证体系', '安全文明施工']),
    );
    expect(cues.some((c) => c.includes('[') || c.includes(']') || c.includes('|'))).toBe(false);
  });
});
