import { DownOutlined, ReloadOutlined } from '@ant-design/icons';
import { App, Button, Dropdown, Space } from 'antd';
import type { RefObject } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, cancelJob, type ProviderPublic } from '../../../api/client';
import { ModelSelect } from '../../../components/ModelSelect';
import { WritingFooterBar } from '../../../layouts/WritingShell';
import { confirmProjectRollback } from '../confirmProjectRollback';
import { JobProgressHint } from '../JobProgressHint';

type Props = {
  projectId: string;
  generating: boolean;
  statusHint: string | null;
  activeJobIdRef: RefObject<string | null>;
  providers: ProviderPublic[];
  modelRef: string | undefined;
  onModelChange: (ref: string | undefined) => void;
  empty: boolean;
  saving: boolean;
  loadFailed: boolean;
  /** 下一步按钮是否禁用（不含 generating） */
  nextBlocked: boolean;
  canBrowseOutline: boolean;
  onGenerate: () => void;
  onSave: () => void;
  onConfirmNext: () => void;
};

/** 规划页底栏：回退 / 生成进度 / 模型 + 保存 + 下一步。 */
export function PlanFooter({
  projectId,
  generating,
  statusHint,
  activeJobIdRef,
  providers,
  modelRef,
  onModelChange,
  empty,
  saving,
  loadFailed,
  nextBlocked,
  canBrowseOutline,
  onGenerate,
  onSave,
  onConfirmNext,
}: Props) {
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const id = projectId;
  return (
    <WritingFooterBar
      left={
        <Dropdown
          menu={{
            items: [
              {
                key: 'extract',
                label: '提取基础信息',
                onClick: () => {
                  if (!id) return;
                  confirmProjectRollback({
                    projectId: id,
                    to: 'extract',
                    onDone: () => navigate(`/bids/${id}/extract`),
                    message,
                    modal,
                  });
                },
              },
            ],
          }}
        >
          <Button icon={<DownOutlined />} disabled={generating}>
            回退
          </Button>
        </Dropdown>
      }
      center={
        generating ? (
          <JobProgressHint
            text={statusHint || '项目规划生成中，请勿离开…'}
            onCancel={() => {
              const jobId = activeJobIdRef.current;
              if (!jobId) {
                message.info('正在请求取消…');
                return;
              }
              void cancelJob(jobId)
                .then(() => message.success('已请求取消'))
                .catch((e) => message.error(e instanceof ApiError ? e.message : '取消失败'));
            }}
          />
        ) : (
          <Space>
            <ModelSelect
              providers={providers}
              value={modelRef}
              onChange={(v) => onModelChange(v || undefined)}
              size="small"
              placeholder="默认模型"
              style={{ width: 200 }}
            />
            <Button icon={<ReloadOutlined />} loading={generating} onClick={onGenerate}>
              {empty ? '生成规划' : '重新生成'}
            </Button>
            <Button onClick={onSave} loading={saving} disabled={generating || loadFailed}>
              保存
            </Button>
            <Button
              type="primary"
              loading={saving}
              disabled={generating || nextBlocked}
              onClick={onConfirmNext}
            >
              {canBrowseOutline ? '查看方案目录' : '生成方案目录'}
            </Button>
          </Space>
        )
      }
    />
  );
}
