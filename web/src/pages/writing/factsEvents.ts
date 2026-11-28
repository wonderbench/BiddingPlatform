const EVENT = 'project-facts-changed';

/** 补遗上传等写入事实候选后，通知顶栏「项目事实」刷新角标。 */
export function notifyProjectFactsChanged(): void {
  window.dispatchEvent(new Event(EVENT));
}

export function onProjectFactsChanged(handler: () => void): () => void {
  window.addEventListener(EVENT, handler);
  return () => window.removeEventListener(EVENT, handler);
}
