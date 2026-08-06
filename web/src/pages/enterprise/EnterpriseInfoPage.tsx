import { Tabs } from 'antd';
import { useState } from 'react';
import { BasicInfoTab } from './tabs/BasicInfoTab';
import { CertificatesTab } from './tabs/CertificatesTab';
import { FinanceTab } from './tabs/FinanceTab';
import { PerformanceTab } from './tabs/PerformanceTab';
import { PersonnelTab } from './tabs/PersonnelTab';

const TAB_ITEMS = [
  { key: 'basic', label: '企业基本信息', children: <BasicInfoTab /> },
  { key: 'personnel', label: '项目人员', children: <PersonnelTab /> },
  { key: 'certificates', label: '企业证书', children: <CertificatesTab /> },
  { key: 'performance', label: '企业业绩', children: <PerformanceTab /> },
  { key: 'finance', label: '财务信息', children: <FinanceTab /> },
];

export function EnterpriseInfoPage() {
  const [active, setActive] = useState('basic');

  return (
    <div className="page ent-page">
      <div className="page-toolbar">
        <h1 className="page-title">企业信息</h1>
      </div>
      <div className="card ent-card">
        <Tabs
          activeKey={active}
          onChange={setActive}
          items={TAB_ITEMS}
          className="ent-main-tabs"
        />
      </div>
    </div>
  );
}
