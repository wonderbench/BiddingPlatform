// @vitest-environment jsdom
import { beforeAll, describe, expect, it } from 'vitest';

import { renderMermaid, validateMermaidSource } from './mermaidRuntime';

// 升级 mermaid 前必须通过的回归样例（见 docs/图片库流程图画板建设方案.md §9.1）。
// 「深色主题下白底 PNG」依赖真实 canvas，单测不覆盖，升级时需浏览器手验。
beforeAll(() => {
  // jsdom 无 SVG 排版能力，给 getBBox 与文本宽度固定值让布局能跑完。
  const proto = window.SVGElement.prototype as unknown as { getBBox?: () => unknown };
  proto.getBBox = () => ({ x: 0, y: 0, width: 80, height: 24 });
  (proto as { getComputedTextLength?: () => number }).getComputedTextLength = () => 60;
});

const textsOf = (svg: string) => (svg.match(/>([^<>]+)</g) ?? []).join('');

describe('mermaid 升级回归样例', () => {
  it('中文节点与边文字正常渲染', async () => {
    const svg = await renderMermaid('flowchart TD\n开始[项目立项]-->|通过|审批[技术负责人审批]');
    const text = textsOf(svg);
    expect(text).toContain('项目立项');
    expect(text).toContain('技术负责人审批');
    expect(text).toContain('通过');
  });

  it('菱形判定节点正常渲染', async () => {
    const svg = await renderMermaid('flowchart TD\nA{是否合格?}-->|是|B[放行]\nA-->|否|C[返工]');
    expect(textsOf(svg)).toContain('是否合格?');
  });

  it('长标签正常渲染', async () => {
    const long = '这是一个非常长的节点标签用于验证换行与布局不会抛错'.repeat(4);
    const svg = await renderMermaid(`flowchart LR\nA[${long}]-->B[结束]`);
    expect(svg).toContain('<svg');
    expect(textsOf(svg)).toContain('结束');
  });

  it('strict 模式下 HTML 被编码', async () => {
    const svg = await renderMermaid('flowchart TD\nA["<b>x</b>"]-->B');
    expect(svg).not.toMatch(/<b>x<\/b>/);
    expect(svg).not.toContain('<script');
  });

  it('语法错误源码渲染抛错', async () => {
    await expect(renderMermaid('flowchart TD\nA-->')).rejects.toBeDefined();
  });

  it('非法 frontmatter 被拒绝', () => {
    expect(validateMermaidSource('---\ntitle: x\n---\nflowchart TD\nA-->B')).toContain('frontmatter');
  });

  it('超大源码被拒绝', () => {
    expect(validateMermaidSource(`flowchart TD\nA[${'x'.repeat(50_001)}]`)).toContain('50000');
  });
});
