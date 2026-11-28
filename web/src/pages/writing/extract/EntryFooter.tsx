import { Button, Dropdown, Space } from 'antd';
import { DownOutlined, ReloadOutlined } from '@ant-design/icons';
import { WritingFooterBar } from '../../../layouts/WritingShell';
import type { EntryDraft } from './useEntryDraft';

/** 底部操作栏：解析 / 重抽 / 保存补录 / 生成项目规划 */
export function EntryFooter({
  d,
  startOrRetryParse,
  runReExtractStructure,
  confirmRefreshScores,
  saveManualPatch,
  goNext,
}: {
  d: EntryDraft;
  startOrRetryParse: () => void;
  runReExtractStructure: () => Promise<void>;
  confirmRefreshScores: () => void;
  saveManualPatch: () => Promise<void>;
  goNext: () => Promise<void>;
}) {
  const {
    creating,
    sourceFileId,
    recognizing,
    extracted,
    jobStatus,
    savingManual,
    overview,
  } = d;
  return (
    <WritingFooterBar
      center={
        <Space>
          <Button
            icon={<ReloadOutlined />}
            disabled={!sourceFileId || creating}
            loading={recognizing}
            onClick={() => startOrRetryParse()}
          >
            {extracted || jobStatus === 'succeeded' || jobStatus === 'manual'
              ? '重新解析'
              : '开始解析'}
          </Button>
          <Dropdown
            disabled={creating || !(extracted || jobStatus === 'succeeded' || jobStatus === 'manual')}
            menu={{
              items: [
                {
                  key: 'structure',
                  label: '重抽目录/清单（零成本）',
                  onClick: () => void runReExtractStructure(),
                },
                {
                  key: 'scores',
                  label: '重抽评分（调用 LLM）',
                  onClick: () => confirmRefreshScores(),
                },
              ],
            }}
          >
            <Button loading={recognizing} icon={<DownOutlined />}>
              重抽目录/清单
            </Button>
          </Dropdown>
          <Button loading={savingManual} disabled={creating || !overview.trim()} onClick={() => void saveManualPatch()}>
            保存补录
          </Button>
          <Button type="primary" size="large" loading={creating || recognizing} onClick={() => void goNext()}>
            生成项目规划
          </Button>
        </Space>
      }
    />
  );
}
