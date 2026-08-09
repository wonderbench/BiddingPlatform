/** 切换页签/模式时保持 `.writing-main` 滚动位置，避免失焦滚顶 */
export function preserveWritingMainScroll(run: () => void) {
  const scroller = document.querySelector('.writing-main') as HTMLElement | null;
  const top = scroller?.scrollTop ?? 0;
  const active = document.activeElement as HTMLElement | null;
  // 切换页签时 aside 在表格/文本域间切换，失焦避免浏览器把焦点元素滚进视口导致跳顶
  if (active && scroller?.contains(active)) {
    active.blur();
  }
  run();
  const restore = () => {
    if (scroller) scroller.scrollTop = top;
  };
  restore();
  requestAnimationFrame(() => {
    restore();
    requestAnimationFrame(restore);
  });
}
