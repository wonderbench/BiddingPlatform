import { describe, expect, it } from 'vitest';
import type { ProjectFactPublic } from '../../api/client';
import {
  addendumHint,
  countConflicts,
  factsBadgeCount,
  isResolvableConflict,
  normalizeCustomValue,
} from './factConflicts';

function fact(status: string, withCandidate: boolean): ProjectFactPublic {
  return {
    id: status + String(withCandidate),
    project_id: 'p',
    fact_key: 'duration',
    fact_value: '12个月',
    source_anchor: null,
    status,
    scope: 'project',
    revision: 1,
    source_file_id: null,
    candidates: withCandidate
      ? [
          {
            id: 'c1',
            candidate_value: '18个月',
            source_kind: 'addendum',
            source_label: '补遗',
            source_file_id: 'f',
            source_file_name: '补遗1.md',
            source_anchor: null,
          },
        ]
      : [],
  };
}

describe('factConflicts', () => {
  it('只把带候选的 conflict 视为可裁决', () => {
    expect(isResolvableConflict(fact('conflict', true))).toBe(true);
    expect(isResolvableConflict(fact('conflict', false))).toBe(false);
    expect(isResolvableConflict(fact('confirmed', true))).toBe(false);
  });

  it('角标：冲突优先，其次待确认', () => {
    expect(countConflicts([fact('conflict', true), fact('extracted', false)])).toBe(1);
    expect(factsBadgeCount([fact('conflict', true), fact('extracted', false)])).toBe(1);
    expect(factsBadgeCount([fact('extracted', false), fact('confirmed', false)])).toBe(1);
    expect(factsBadgeCount([])).toBe(0);
  });

  it('补遗提示与自定义值规整', () => {
    expect(addendumHint('addendum')).toBe('补遗通常以最新为准');
    expect(addendumHint('original')).toBeNull();
    expect(normalizeCustomValue('  20个月 ')).toBe('20个月');
    expect(normalizeCustomValue('   ')).toBeNull();
  });
});
