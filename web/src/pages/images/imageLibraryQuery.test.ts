import { describe, expect, it } from 'vitest';
import {
  DEFAULT_FILTERS,
  buildImageQuery,
  hasActiveFilters,
  normalizeTags,
  tagsError,
} from './imageLibraryQuery';

describe('normalizeTags', () => {
  it('trims, lowercases, collapses spaces and de-duplicates in order', () => {
    expect(normalizeTags([' 沥青  路面 ', '沥青 路面', 'ABC', 'abc', '', '  '])).toEqual([
      '沥青 路面',
      'abc',
    ]);
  });

  it('returns empty for empty input', () => {
    expect(normalizeTags([])).toEqual([]);
  });
});

describe('tagsError', () => {
  it('accepts boundary sizes and rejects overflow', () => {
    expect(tagsError(['x'.repeat(20)])).toBeNull();
    expect(tagsError(Array.from({ length: 10 }, (_, i) => `t${i}`))).toBeNull();
    expect(tagsError(['x'.repeat(21)])).toMatch(/最长/);
    expect(tagsError(Array.from({ length: 11 }, (_, i) => `t${i}`))).toMatch(/最多/);
  });
});

describe('buildImageQuery', () => {
  it('builds paging offset and omits empty filters', () => {
    expect(buildImageQuery('g1', DEFAULT_FILTERS, 3, 20)).toEqual({
      gallery_id: 'g1',
      sort: 'recent',
      limit: '20',
      offset: '40',
    });
  });

  it('includes active filters', () => {
    const params = buildImageQuery(
      'g1',
      { q: ' 摊铺 ', tag: '设备', category: '施工', unusedOnly: true, sort: 'name' },
      1,
      40,
    );
    expect(params).toMatchObject({
      q: '摊铺',
      tag: '设备',
      category: '施工',
      unused_only: 'true',
      sort: 'name',
      offset: '0',
    });
  });
});

describe('hasActiveFilters', () => {
  it('ignores sort and whitespace-only query', () => {
    expect(hasActiveFilters({ ...DEFAULT_FILTERS, q: '  ', sort: 'name' })).toBe(false);
    expect(hasActiveFilters({ ...DEFAULT_FILTERS, unusedOnly: true })).toBe(true);
  });
});
