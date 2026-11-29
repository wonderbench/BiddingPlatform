import { useState } from 'react';

/**
 * 弹窗"打开/依赖变化时重置内部状态"：返回一个 key，供外层挂到内容组件上以整体重挂载。
 * active 由关到开、或 active 期间 deps 引用变化时 key 自增；关闭期间不变，保留退场动画内容。
 */
export function useResetKey(active: boolean, deps: readonly unknown[]): number {
  const [snap, setSnap] = useState({ active, deps, key: 0 });
  const changed =
    active &&
    (!snap.active ||
      deps.length !== snap.deps.length ||
      deps.some((d, i) => !Object.is(d, snap.deps[i])));
  if (changed) {
    // 渲染期调整自身 state（React 官方推荐替代 effect 的写法）
    setSnap({ active, deps, key: snap.key + 1 });
  } else if (!active && snap.active) {
    setSnap({ ...snap, active });
  }
  return changed ? snap.key + 1 : snap.key;
}
