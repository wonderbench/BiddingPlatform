import { useAuth } from '../../contexts/AuthContext';
import { ViewerDashboardPage } from '../observe/ViewerDashboardPage';
import { HomePage } from './HomePage';

/** 按角色分流：观察端独立仪表盘，写标端保留原首页 */
export function HomeEntry() {
  const { user, loading } = useAuth();
  if (loading) return null;
  if (user?.role === 'viewer') {
    return <ViewerDashboardPage />;
  }
  return <HomePage />;
}
