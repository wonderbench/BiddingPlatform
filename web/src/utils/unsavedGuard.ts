/** 路由级未保存守卫：仅当存在未保存修改且路径真正变化时才拦截（查询串/hash 变化不拦截） */
export function shouldBlockNavigation(
  dirty: boolean,
  currentPathname: string,
  nextPathname: string,
): boolean {
  return dirty && currentPathname !== nextPathname;
}
