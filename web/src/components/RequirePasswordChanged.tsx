import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { AuthDegradedPanel } from '../contexts/AuthContext';
import { useAuth } from '../contexts/useAuth';

/** 首登强制改密：除个人中心外禁止访问其他路由；网络降级显示可重试页 */
export function RequirePasswordChanged() {
  const { user, loading, status, authError, refreshMe } = useAuth();
  const location = useLocation();

  if (loading) {
    return null;
  }
  if (status === 'degraded' || (status !== 'authenticated' && !user)) {
    if (status === 'unauthenticated') {
      return <Navigate to={`/login?redirect=${encodeURIComponent(location.pathname)}`} replace />;
    }
    return (
      <AuthDegradedPanel
        message={authError || '网络异常，请重试'}
        onRetry={() => {
          void refreshMe();
        }}
      />
    );
  }
  if (!user) {
    return (
      <AuthDegradedPanel
        message={authError || '登录状态异常，请重试'}
        onRetry={() => {
          void refreshMe();
        }}
      />
    );
  }
  if (user.must_change_password && location.pathname !== '/account') {
    return <Navigate to="/account?forcePassword=1" replace />;
  }
  return <Outlet />;
}
