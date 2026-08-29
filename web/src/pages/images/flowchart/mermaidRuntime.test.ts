import { describe, expect, it } from 'vitest';

import { validateMermaidSource } from './mermaidRuntime';

describe('validateMermaidSource', () => {
  it('拒绝带空格的配置 directive', () => {
    expect(validateMermaidSource("%% { init: { theme: 'dark' } } %%\nflowchart TD\nA-->B"))
      .toContain('directive');
  });

  it('允许空白和注释源码暂存', () => {
    expect(validateMermaidSource('  \n%% 备注')).toBeNull();
  });

  it('统计中文节点和孤立节点', () => {
    const chineseEdges = Array.from({ length: 81 }, (_, index) => `节点${index}-->节点${index + 1}`);
    expect(validateMermaidSource(`flowchart TD\n${chineseEdges.join('\n')}`)).toContain('80');

    const bareNodes = Array.from({ length: 81 }, (_, index) => `N${index}`);
    expect(validateMermaidSource(`flowchart TD\n${bareNodes.join('\n')}`)).toContain('80');
  });
});
