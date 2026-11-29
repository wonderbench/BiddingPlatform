import { Alert, Button, Checkbox } from 'antd';
import type { ExportPreflightPublic } from '../../../api/client';
import { ExportQcGate } from '../ExportQcGate';
import styles from '../ExportPage.module.css';

type Props = {
  preflight: ExportPreflightPublic | null;
  preflightFailed: boolean;
  blind: boolean;
  allowImagePlaceholder: boolean;
  acknowledgeQcErrors: boolean;
  onAllowImagePlaceholderChange: (checked: boolean) => void;
  onAcknowledgeQcErrorsChange: (checked: boolean) => void;
  onRetryPreflight: () => void;
};

/** 导出预检门禁提示：预检失败、评分覆盖、空章、失效图片、QC、暗标命中。 */
export function ExportGateAlerts({
  preflight,
  preflightFailed,
  blind,
  allowImagePlaceholder,
  acknowledgeQcErrors,
  onAllowImagePlaceholderChange,
  onAcknowledgeQcErrorsChange,
  onRetryPreflight,
}: Props) {
  const imageIssues = preflight?.image_issues ?? [];
  const hasImageIssues = imageIssues.length > 0;
  const qcErrorCount = preflight?.qc_error_count ?? 0;
  const blindHits = preflight?.blind_hits ?? [];
  const scoreCoverageWarn = preflight?.checks?.find((c) => c.id === 'score_coverage' && !c.ok);
  const emptyChaptersHint = preflight?.checks?.find(
    (c) => c.id === 'empty_chapters' && c.message.includes('无正文'),
  );
  const imagesCheck = preflight?.checks?.find((c) => c.id === 'images' && !c.ok);

  return (
    <>
      {preflightFailed ? (
        <Alert
          className={styles.gateAlert}
          type="error"
          showIcon
          message="导出预检加载失败"
          action={
            <Button size="small" onClick={onRetryPreflight}>
              重试
            </Button>
          }
        />
      ) : null}

      {scoreCoverageWarn ? (
        <Alert
          className={styles.gateAlert}
          type="warning"
          showIcon
          message={scoreCoverageWarn.message}
        />
      ) : null}

      {emptyChaptersHint ? (
        <Alert
          className={styles.gateAlert}
          type="warning"
          showIcon
          message={emptyChaptersHint.message}
        />
      ) : null}

      {hasImageIssues ? (
        <Alert
          className={styles.gateAlert}
          type="error"
          showIcon
          message={imagesCheck?.message || `正文含 ${imageIssues.length} 处失效图片，默认阻断导出`}
          description={
            <div>
              <ul style={{ margin: '8px 0', paddingLeft: 18 }}>
                {imageIssues.slice(0, 8).map((issue) => (
                  <li key={`${issue.chapter_id}-${issue.image_id || issue.url}`}>
                    「{issue.chapter_title || '未命名章节'}」
                    {issue.reason === 'missing'
                      ? '图片已删除'
                      : issue.reason === 'file_missing'
                        ? '图片文件缺失'
                        : '无权限访问'}
                  </li>
                ))}
                {imageIssues.length > 8 ? <li>…其余 {imageIssues.length - 8} 处</li> : null}
              </ul>
              <Checkbox
                checked={allowImagePlaceholder}
                onChange={(e) => onAllowImagePlaceholderChange(e.target.checked)}
              >
                确认以占位符导出缺图（正式交稿前请补齐图片）
              </Checkbox>
            </div>
          }
        />
      ) : null}

      <ExportQcGate
        qcErrorCount={qcErrorCount}
        message={preflight?.checks?.find((c) => c.id === 'qc')?.message}
        acknowledged={acknowledgeQcErrors}
        onAcknowledgedChange={onAcknowledgeQcErrorsChange}
      />

      {blind && blindHits.length > 0 ? (
        <Alert
          className={styles.gateAlert}
          type="warning"
          showIcon
          message={`暗标提示：正文/目录仍可能含「${blindHits.slice(0, 5).join('、')}${blindHits.length > 5 ? '…' : ''}」，导出会尝试隐去企业称谓。`}
        />
      ) : null}
    </>
  );
}
