import { describe, expect, it } from 'vitest';
import type { PlanPublic } from '../../../api/client';
import {
  catalogLinesFromOverview,
  isSubstantialPlanContent,
  planDisplayContent,
} from './planHelpers';

describe('isSubstantialPlanContent', () => {
  it('短文本与进度占位不算实质正文', () => {
    expect(isSubstantialPlanContent('短')).toBe(false);
    expect(isSubstantialPlanContent(`正在生成规划结构…${'x'.repeat(60)}`)).toBe(false);
    expect(isSubstantialPlanContent('x'.repeat(51))).toBe(true);
  });
});

describe('planDisplayContent', () => {
  it('生成中或未发布草稿优先展示草稿预览', () => {
    const base = { content_md: '正式', draft_preview: '草稿' } as PlanPublic;
    expect(planDisplayContent({ ...base, generating: true })).toBe('草稿');
    expect(planDisplayContent({ ...base, unpublished_draft: true })).toBe('草稿');
    expect(planDisplayContent(base)).toBe('正式');
  });
});

describe('catalogLinesFromOverview', () => {
  it('按依据模式摘取目录行', () => {
    expect(catalogLinesFromOverview({ tech_dir: ' a \nb' }, 'tech_dir')).toEqual(['a', 'b']);
    expect(catalogLinesFromOverview({ existing_toc: [], toc: ['t'] }, 'existing')).toEqual(['t']);
    expect(
      catalogLinesFromOverview({ part_basis_text: ['依据工程量清单x', 'k'] }, 'part'),
    ).toEqual(['k']);
    expect(catalogLinesFromOverview({}, 'score')).toEqual([]);
  });
});
