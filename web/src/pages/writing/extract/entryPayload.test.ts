import { describe, expect, it } from 'vitest';
import type { ScoreItem } from '../../../utils/scoreItems';
import { buildOverviewPayload, buildScoresPayload, type OverviewPayloadInput } from './entryPayload';

const base: OverviewPayloadInput = {
  title: '  ',
  overview: ' 概况 ',
  tocText: '第一章\n\n 第二章 ',
  techDirText: '技术A\n技术B',
  existingTocText: '1 已有\n   1.1 子项  \n',
  partBasisText: '',
  basis: '按技术评分项',
  basisEditorValue: '',
  lots: [],
  lotRules: '',
  selectedLotId: null,
  overviewFacts: null,
  overviewExtras: {},
};

describe('buildScoresPayload', () => {
  it('丢弃空行，名称缺省取细则首行，再缺省用占位', () => {
    const items = [
      { id: 'a', name: ' ', detail: '细则一\n第二行', points: 5 },
      { id: 'b', name: '', detail: '' },
      { id: 'c', name: ' 名称 ', detail: ' ', points: undefined, category: '技术' },
      { id: 'd', name: '', detail: '\n' },
    ] as unknown as ScoreItem[];
    const out = buildScoresPayload(items);
    expect(out.map((o) => o.id)).toEqual(['a', 'c']);
    expect(out[0]).toMatchObject({ name: '细则一', points: 5, source: 'manual' });
    expect(out[1]).toMatchObject({ name: '名称', points: null, category: '技术' });
    expect(out[1]).not.toHaveProperty('section');
  });
});

describe('buildOverviewPayload', () => {
  it('评分模式：toc 保留招文总目录，标题缺省为未命名方案', () => {
    const p = buildOverviewPayload(base);
    expect(p.title).toBe('未命名方案');
    expect(p.summary).toBe('概况');
    expect(p.basis_mode).toBe('score');
    expect(p.toc).toEqual(['第一章', '第二章']);
    expect(p.lot_rules).toBeNull();
    expect(p).not.toHaveProperty('facts');
  });

  it('技术标目录模式：优先 tech_dir，缺失时回落招文目录', () => {
    expect(buildOverviewPayload({ ...base, basis: '按技术标目录要求' }).toc).toEqual(['技术A', '技术B']);
    expect(
      buildOverviewPayload({ ...base, basis: '按技术标目录要求', techDirText: '' }).toc,
    ).toEqual(['第一章', '第二章']);
  });

  it('已有目录模式：保留行尾外的缩进裁剪后落入 toc', () => {
    const p = buildOverviewPayload({ ...base, basis: '按已有目录生成' });
    expect(p.basis_mode).toBe('existing');
    expect(p.toc).toEqual(['1 已有', '1.1 子项']);
    expect(p.existing_toc).toEqual(['1 已有', '   1.1 子项']);
  });

  it('分部分项模式：剔除「依据工程量清单」提示行，空则回落招文目录', () => {
    const withHint = buildOverviewPayload({
      ...base,
      basis: '按分部分项',
      basisEditorValue: '依据工程量清单生成分部分项目录：\n清单行',
    });
    expect(withHint.basis_mode).toBe('part');
    expect(withHint.toc).toEqual(['清单行']);
    const empty = buildOverviewPayload({ ...base, basis: '按分部分项' });
    expect(empty.toc).toEqual(['第一章', '第二章']);
  });

  it('可选字段仅在有值时写入', () => {
    const p = buildOverviewPayload({
      ...base,
      lotRules: '规则',
      selectedLotId: 'L1',
      overviewExtras: { missing_fields: ['a'], summary_source: 'llm', procurement_scope: { items: [] } },
    });
    expect(p).toMatchObject({
      lot_rules: '规则',
      selected_lot_id: 'L1',
      missing_fields: ['a'],
      summary_source: 'llm',
      procurement_scope: { items: [] },
    });
  });
});
