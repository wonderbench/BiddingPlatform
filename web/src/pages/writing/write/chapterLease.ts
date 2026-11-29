/** 章节软编辑租约：心跳间隔与提示文案（服务端 TTL 90s，丢一次心跳仍有效）。 */

export const LEASE_HEARTBEAT_MS = 30_000;

/** ISO 时间 -> 本地 hh:mm；无法解析时返回空串。 */
export function formatLeaseSince(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function leaseAlertText(editor: { username: string; since: string }): string {
  const at = formatLeaseSince(editor.since);
  const when = at ? `（自 ${at} 起）` : '';
  return `${editor.username} 正在编辑本章${when}，同时修改可能产生冲突`;
}
