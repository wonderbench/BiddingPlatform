import { describe, expect, it } from 'vitest';
import { isJobTerminalStatus, jobOutcomeLabel } from './jobStatus';

describe('isJobTerminalStatus', () => {
  it('treats succeeded/failed/cancelled as terminal', () => {
    expect(isJobTerminalStatus('succeeded')).toBe(true);
    expect(isJobTerminalStatus('failed')).toBe(true);
    expect(isJobTerminalStatus('cancelled')).toBe(true);
    expect(isJobTerminalStatus('running')).toBe(false);
    expect(isJobTerminalStatus('pending')).toBe(false);
  });
});

describe('jobOutcomeLabel', () => {
  it('surfaces succeeded_with_errors and cancelled', () => {
    expect(
      jobOutcomeLabel({
        status: 'succeeded',
        result: { outcome: 'succeeded_with_errors', errors: ['x'] },
      }),
    ).toBe('部分成功');
    expect(jobOutcomeLabel({ status: 'cancelled', result: { outcome: 'cancelled' } })).toBe(
      '已取消',
    );
  });
});
