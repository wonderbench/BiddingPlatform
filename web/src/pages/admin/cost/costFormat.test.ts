import { describe, expect, it } from 'vitest';
import { compareCost, formatCny, formatTokens, operationLabel } from './costFormat';

describe('formatCny', () => {
  it('shows 未定价 for null, never 0', () => {
    expect(formatCny(null)).toBe('未定价');
    expect(formatCny(0)).toBe('¥0.00');
  });
  it('formats small and normal amounts', () => {
    expect(formatCny(0.004)).toBe('< ¥0.01');
    expect(formatCny(12.345)).toBe('¥12.35');
  });
});

describe('compareCost', () => {
  it('sorts unpriced after priced', () => {
    const sorted = [null, 3, 1].sort(compareCost);
    expect(sorted).toEqual([1, 3, null]);
  });
});

describe('formatTokens / operationLabel', () => {
  it('abbreviates token counts', () => {
    expect(formatTokens(999)).toBe('999');
    expect(formatTokens(1500)).toBe('1.5K');
    expect(formatTokens(2_500_000)).toBe('2.50M');
  });
  it('maps known operations and falls back to raw key', () => {
    expect(operationLabel('gen_plan')).toBe('方案生成');
    expect(operationLabel('whatever')).toBe('whatever');
    expect(operationLabel(null)).toBe('—');
  });
});
