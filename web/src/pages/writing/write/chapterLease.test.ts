import { describe, expect, it } from 'vitest';
import { formatLeaseSince, leaseAlertText } from './chapterLease';

describe('chapterLease', () => {
  it('formatLeaseSince 输出本地 hh:mm，非法时间返回空串', () => {
    const d = new Date(2026, 10, 29, 9, 5);
    expect(formatLeaseSince(d.toISOString())).toBe('09:05');
    expect(formatLeaseSince('not-a-date')).toBe('');
  });

  it('leaseAlertText 含用户名与起始时间，时间缺失时省略括号', () => {
    const d = new Date(2026, 10, 29, 14, 30);
    expect(leaseAlertText({ username: '张三', since: d.toISOString() })).toBe(
      '张三 正在编辑本章（自 14:30 起），同时修改可能产生冲突',
    );
    expect(leaseAlertText({ username: '张三', since: 'x' })).toBe(
      '张三 正在编辑本章，同时修改可能产生冲突',
    );
  });
});
