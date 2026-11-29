/** Vditor 运行时资源（lute/KaTeX/图标/i18n）的同源托管路径，供 Vditor `cdn` 选项使用 */
export function vditorCdnBase(version: string): string {
  return `/vendor/vditor/${version}`;
}
