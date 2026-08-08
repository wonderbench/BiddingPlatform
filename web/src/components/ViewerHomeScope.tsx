import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';

/** 观察端仅允许首页仪表盘与个人中心，其它路径统一回 /home */
export function ViewerHomeScope() {
  const { user, loading } = useAuth();
  const { pathname } = useLocation();

  if (loading) return null;

  if (user?.role === 'viewer') {
    if (pathname !== '/home' && pathname !== '/account') {
      return <Navigate to="/home" replace />;
    }
  }

  return <Outlet />;
}
