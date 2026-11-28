import { Tabs } from 'antd';
import { useMemo } from 'react';
import { useAuth } from '../../contexts/AuthContext';
import { ActivitiesPanel } from './ActivitiesPage';
import { AdminJobsPanel } from './AdminJobsPage';
import { AdminUsersPanel } from './AdminUsersPage';
import { CostPanel } from './cost/CostPanel';
import { UsagePanel } from './UsagePage';

/** 团队协作：成员用量 / 成本 / Job 运维 / 行为日志 / 用户管理 */
export function TeamCollaborationPage() {
  const { user } = useAuth();
  const isAdmin = user?.role === 'admin';

  const tabItems = useMemo(
    () => [
      { key: 'usage', label: '成员用量', children: <UsagePanel /> },
      { key: 'cost', label: '成本', children: <CostPanel /> },
      { key: 'jobs', label: '任务运维', children: <AdminJobsPanel /> },
      { key: 'activities', label: '行为日志', children: <ActivitiesPanel /> },
      ...(isAdmin
        ? [{ key: 'users', label: '用户管理', children: <AdminUsersPanel /> }]
        : []),
    ],
    [isAdmin],
  );

  return (
    <div className="page">
      <div className="page-toolbar">
        <h1 className="page-title">团队协作</h1>
      </div>

      <div className="card">
        <Tabs items={tabItems} />
      </div>
    </div>
  );
}
