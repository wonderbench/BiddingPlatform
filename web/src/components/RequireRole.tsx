import { Navigate, Outlet } from 'react-router-dom';
import { useAuth, type UserRole } from '../contexts/AuthContext';

export function RequireRole({ allowed }: { allowed: readonly UserRole[] }) {
  const { user, loading } = useAuth();

  if (loading) return null;

  const role = user?.role as UserRole | undefined;
  if (!role || !allowed.includes(role)) {
    return <Navigate to="/home" replace />;
  }

  return <Outlet />;
}
