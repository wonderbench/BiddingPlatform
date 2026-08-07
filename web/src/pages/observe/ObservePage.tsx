import { Button, Typography } from 'antd';
import { Link } from 'react-router-dom';

export function ObservePage() {
  return (
    <div className="page">
      <div className="page-toolbar">
        <h1 className="page-title">观察面板</h1>
      </div>
      <div className="card section-block">
        <Typography.Paragraph>统计面板开发中。</Typography.Paragraph>
        <Typography.Paragraph type="secondary">
          可先查看成员用量与行为日志。
        </Typography.Paragraph>
        <div style={{ display: 'flex', gap: 12 }}>
          <Link to="/admin/usage">
            <Button type="primary">成员用量</Button>
          </Link>
          <Link to="/admin/activities">
            <Button>行为日志</Button>
          </Link>
        </div>
      </div>
    </div>
  );
}
