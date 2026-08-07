import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';

/** 首登强制改密：除个人中心外禁止访问其他路由 */
export function RequirePasswordChanged() {
  const { user, loading } = useAuth();
  const location = useLocation();

  if (loading || !user) {
    return null;
  }
  if (user.must_change_password && location.pathname !== '/account') {
    return <Navigate to="/account?forcePassword=1" replace />;
  }
  return <Outlet />;
}
