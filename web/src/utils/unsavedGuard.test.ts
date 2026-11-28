import { describe, expect, it } from 'vitest';
import { shouldBlockNavigation } from './unsavedGuard';

describe('shouldBlockNavigation', () => {
  it('does not block when clean', () => {
    expect(shouldBlockNavigation(false, '/bids/1/plan', '/bids/1/outline')).toBe(false);
  });

  it('blocks when dirty and pathname changes', () => {
    expect(shouldBlockNavigation(true, '/bids/1/plan', '/bids/1/outline')).toBe(true);
    expect(shouldBlockNavigation(true, '/bids/1/plan', '/bids/2/plan')).toBe(true);
  });

  it('does not block when dirty but pathname is unchanged', () => {
    expect(shouldBlockNavigation(true, '/assets/images', '/assets/images')).toBe(false);
  });
});
