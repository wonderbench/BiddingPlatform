import { Empty } from 'antd';

interface PlaceholderPageProps {
  title: string;
}

export function PlaceholderPage({ title }: PlaceholderPageProps) {
  return (
    <div className="page">
      <div className="page-toolbar">
        <h1 className="page-title">{title}</h1>
      </div>
      <div className="card">
        <Empty description="规划中（本期未纳入 P0）" />
      </div>
    </div>
  );
}
