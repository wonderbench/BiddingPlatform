import { describe, expect, it } from 'vitest';
import { vditorCdnBase } from './vditorCdn';

describe('vditorCdnBase', () => {
  it('按版本拼出同源路径，不含外部域名与尾部斜杠', () => {
    expect(vditorCdnBase('3.11.2')).toBe('/vendor/vditor/3.11.2');
  });
});
