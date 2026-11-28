import { DownOutlined, ReloadOutlined } from '@ant-design/icons';
import { Alert, App, Button, Dropdown, Space } from 'antd';
import { useNavigate } from 'react-router-dom';
import type { ProviderPublic } from '../../../api/client';
import { ModelSelect } from '../../../components/ModelSelect';
import { WritingFooterBar } from '../../../layouts/WritingShell';
import { confirmProjectRollback } from '../confirmProjectRollback';
import { JobProgressHint } from '../JobProgressHint';

type Props = {
  projectId: string;
  generating: boolean;
  watching: boolean;
  coverageBanner: string | null;
  statusHint: string | null;
  providers: ProviderPublic[];
  modelRef: string | undefined;
  onModelChange: (v: string | undefined) => void;
  hasDirections: boolean;
  empty: boolean;
  saving: boolean;
  canBrowseWrite: boolean;
  onCancelGenerate: () => void;
  onGenerate: (mode: 'pipeline' | 'tree') => void;
  onDiffAll: () => void;
  onConfirmNext: () => void;
  onSave: () => void;
};

export function OutlineFooter(p: Props) {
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
                key: 'plan',
                label: '生成项目规划',
                onClick: () => {
                  if (!id) return;
                  confirmProjectRollback({
                    projectId: id,
                    to: 'plan',
                    onDone: () => navigate(`/bids/${id}/plan`),
                    message,
                    modal,
                  });
                },
              },
            ],
          }}
        >
          <Button icon={<DownOutlined />} disabled={p.generating}>
            回退
          </Button>
        </Dropdown>
      }
      center={
        <Space direction="vertical" size={4} style={{ width: '100%' }}>
          {/* 黄灯仅观测提示，不得替换操作区 */}
          {p.coverageBanner ? (
            <Alert type="warning" showIcon message={p.coverageBanner} banner />
          ) : null}
          {p.watching ? (
            <JobProgressHint
              text={p.statusHint || '目录生成中…'}
              onCancel={p.onCancelGenerate}
            />
          ) : (
            <Space>
              <ModelSelect
                providers={p.providers}
                value={p.modelRef}
                onChange={(v) => p.onModelChange(v || undefined)}
                size="small"
                placeholder="默认模型"
                style={{ width: 200 }}
              />
              {p.hasDirections ? (
                <Dropdown.Button
                  icon={<DownOutlined />}
                  onClick={() => p.onGenerate('tree')}
                  menu={{
                    items: [
                      {
                        key: 'pipeline',
                        label: '连同编写方向重新生成',
                        onClick: () => p.onGenerate('pipeline'),
                      },
                    ],
                  }}
                >
                  重新生成目录
                </Dropdown.Button>
              ) : (
                <Button icon={<ReloadOutlined />} onClick={() => p.onGenerate('pipeline')}>
                  生成目录
                </Button>
              )}
              <Button disabled={p.empty || p.generating} onClick={p.onDiffAll}>
                一键差异化
              </Button>
              <Button type="primary" loading={p.saving} onClick={p.onConfirmNext}>
                {p.canBrowseWrite ? '查看方案正文' : '下一步：生成方案正文'}
              </Button>
              <Button onClick={p.onSave} loading={p.saving} disabled={p.generating}>
                保存
              </Button>
            </Space>
          )}
        </Space>
      }
    />
  );
}
