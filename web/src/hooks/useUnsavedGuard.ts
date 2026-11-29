import { useEffect, useLayoutEffect, useRef } from 'react';
import { App } from 'antd';
import { useBlocker } from 'react-router-dom';
import { shouldBlockNavigation } from '../utils/unsavedGuard';

/**
 * 路由级未保存修改守卫：dirty 时拦截站内路由跳转（弹确认）并挂 beforeunload（刷新/关页）。
 * 需运行在 data router（createBrowserRouter）之下。
 */
export function useUnsavedGuard(dirty: boolean, opts?: { message?: string }) {
  const { modal } = App.useApp();
  const dirtyRef = useRef(dirty);
  // 提交阶段（layout effect）同步更新：先于浏览器绘制与后续 navigate，
  // 页面"保存→立即 navigate"时 blocker 读到的是最新值，避免误拦
  useLayoutEffect(() => {
    dirtyRef.current = dirty;
  }, [dirty]);
  const confirmingRef = useRef(false);
  const content = opts?.message ?? '离开后，当前页面未保存的内容将丢失。';

  const blocker = useBlocker(({ currentLocation, nextLocation }) =>
    shouldBlockNavigation(dirtyRef.current, currentLocation.pathname, nextLocation.pathname),
  );

  useEffect(() => {
    if (blocker.state !== 'blocked' || confirmingRef.current) return;
    confirmingRef.current = true;
    modal.confirm({
      title: '有未保存的修改',
      content,
      okText: '离开',
      okButtonProps: { danger: true },
      cancelText: '留在此页',
      onOk: () => {
        confirmingRef.current = false;
        blocker.proceed();
      },
      onCancel: () => {
        confirmingRef.current = false;
        blocker.reset();
      },
    });
  }, [blocker, content, modal]);

  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirty]);
}
