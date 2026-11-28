import { DownOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { App, Button, Dropdown, Space } from 'antd';
import { useNavigate } from 'react-router-dom';
import type { OutlineNodePublic, ChapterPublic, ProviderPublic } from '../../../api/client';
import { ModelSelect } from '../../../components/ModelSelect';
import { WritingFooterBar } from '../../../layouts/WritingShell';
import { confirmProjectRollback } from '../confirmProjectRollback';
import { ImportProposalButton } from './ImportProposalButton';
import { ProposalPendingDrawer } from './ProposalPendingDrawer';

type Props = {
  projectId: string;
  writing: boolean;
  stopping: boolean;
  tree: OutlineNodePublic[];
  chapterByNode: Map<string, ChapterPublic>;
  providers: ProviderPublic[];
  modelRef: string | undefined;
  onModelChange: (v: string | undefined) => void;
  batchDisabled: boolean;
  batchLabel: string;
  onStop: () => void;
  onBatchAll: () => void;
  onReload: () => void;
};

export function WriteFooter(p: Props) {
  const { message, modal } = App.useApp();
  const navigate = useNavigate();
  const id = p.projectId;
  return (
    <WritingFooterBar
      left={
        <Dropdown
          menu={{
            items: [
              {
                key: 'outline',
                label: '生成方案目录',
                onClick: () => {
                  if (!id) return;
                  confirmProjectRollback({
                    projectId: id,
                    to: 'outline',
                    onDone: () => navigate(`/bids/${id}/outline`),
                    message,
                    modal,
                  });
                },
              },
            ],
          }}
        >
          <Button icon={<DownOutlined />} disabled={p.writing || p.stopping}>
            回退
          </Button>
        </Dropdown>
      }
      center={
        p.writing ? (
          <Button danger size="large" onClick={p.onStop} disabled={p.stopping}>
            终止
          </Button>
        ) : p.stopping ? (
          <Button size="large" loading disabled>
            正在终止…
          </Button>
        ) : (
          <Space>
            <ImportProposalButton
              projectId={id}
              disabled={p.writing || p.stopping}
              onImported={p.onReload}
            />
            <ProposalPendingDrawer
              projectId={id}
              tree={p.tree}
              chapterByNode={p.chapterByNode}
              disabled={p.writing || p.stopping}
              onChanged={p.onReload}
            />
            <ModelSelect
              providers={p.providers}
              value={p.modelRef}
              onChange={(v) => p.onModelChange(v || undefined)}
              size="middle"
              placeholder="默认模型"
              style={{ width: 200 }}
            />
            <Button
              type="primary"
              size="large"
              icon={<ThunderboltOutlined />}
              disabled={p.batchDisabled}
              onClick={p.onBatchAll}
            >
              {p.batchLabel}
            </Button>
          </Space>
        )
      }
      right={
        <Button type="primary" onClick={() => navigate(`/bids/${id}/export`)}>
          去导出
        </Button>
      }
    />
  );
}
