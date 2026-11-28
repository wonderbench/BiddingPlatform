import { describe, expect, it } from 'vitest';
import type { ProposalPreview } from '../../../api/client';
import {
  buildApplyItems,
  buildProposalRows,
  confidenceText,
  duplicateSectionIndexes,
  needsConflictChoice,
} from './proposalRows';

const preview = {
  sections: [],
  unmatched_sections: [],
  leaves: [
    {
      outline_node_id: 'a',
      chapter_id: 'ca',
      chapter_version: 3,
      title: 'A',
      status: 'conflict',
      section_index: 0,
      section_title: 'A',
      confidence: 1,
      existing_chars: 5,
    },
    {
      outline_node_id: 'b',
      chapter_id: '',
      chapter_version: 1,
      title: 'B',
      status: 'unmatched_leaf',
    },
  ],
} as unknown as ProposalPreview;

describe('proposalRows', () => {
  it('defaults conflicts to keep and skips unmatched leaves when applying', () => {
    const rows = buildProposalRows(preview);
    expect(rows[0].onConflict).toBe('keep');
    expect(needsConflictChoice(rows[0])).toBe(true);
    expect(needsConflictChoice(rows[1])).toBe(false);
    expect(buildApplyItems(rows)).toEqual([
      { outline_node_id: 'a', section_index: 0, expected_version: 3, on_conflict: 'keep' },
    ]);
  });

  it('honours overwrite choice and manual section override', () => {
    const rows = buildProposalRows(preview);
    rows[0].onConflict = 'overwrite';
    rows[1].sectionIndex = 2;
    const items = buildApplyItems(rows);
    expect(items[0].on_conflict).toBe('overwrite');
    expect(items[1]).toMatchObject({ outline_node_id: 'b', section_index: 2, on_conflict: 'keep' });
  });

  it('detects a section used by two leaves', () => {
    const rows = buildProposalRows(preview);
    rows[1].sectionIndex = 0;
    expect([...duplicateSectionIndexes(rows)]).toEqual([0]);
  });

  it('formats confidence', () => {
    expect(confidenceText(0.95)).toBe('95%');
    expect(confidenceText(null)).toBe('—');
  });
});
