import { Steps } from 'antd';
import { useNavigate } from 'react-router-dom';
import type { BidStage } from '../data/mock';

const steps: { key: BidStage; title: string }[] = [
  { key: 'extract', title: '提取' },
  { key: 'plan', title: '规划' },
  { key: 'outline', title: '目录' },
  { key: 'write', title: '正文' },
  { key: 'export', title: '导出' },
];

const order: BidStage[] = ['extract', 'plan', 'outline', 'write', 'export'];

interface StepHeaderProps {
  bidId: string;
  current: BidStage;
  reached?: BidStage;
}

export function StepHeader({ bidId, current, reached = current }: StepHeaderProps) {
  const navigate = useNavigate();
  const currentIndex = order.indexOf(current);
  const reachedIndex = order.indexOf(reached);

  return (
    <div className="workspace-steps">
      <Steps
        size="small"
        current={currentIndex}
        items={steps.map((s, i) => ({
          title: s.title,
          disabled: i > reachedIndex,
          onClick: () => {
            if (i <= reachedIndex) {
              navigate(`/bids/${bidId}/${s.key}`);
            }
          },
          style: i <= reachedIndex ? { cursor: 'pointer' } : undefined,
        }))}
      />
    </div>
  );
}
