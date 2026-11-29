import { SafetyCertificateOutlined } from '@ant-design/icons';
import { Alert, App, Button, Drawer, Empty, Radio, Spin, Tag, Typography } from 'antd';
import { useEffect, useMemo, useState } from 'react';
import {
  ApiError,
  runChapterQc,
  runProjectQc,
  type ProjectQcPublic,
} from '../../../api/client';
import {
  QC_SEVERITY_COLOR,
  QC_SEVERITY_LABEL,
  formatQcSummary,
  groupQcByChapter,
  qcRuleLabel,
} from '../../../utils/qcFindings';
import styles from './WriteQcPanel.module.css';

interface WriteQcPanelProps {
  projectId: string | undefined;
  currentChapterId: string | undefined;
  /** 点击问题后在撰写页打开对应章节 */
  onOpenChapter: (chapterId: string) => void;
}

type Scope = 'chapter' | 'project';

/** 撰写页质检入口：当前章 / 全文，结果按章分组，点击问题跳转到章节。 */
export function WriteQcPanel({ projectId, currentChapterId, onOpenChapter }: WriteQcPanelProps) {
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [scope, setScope] = useState<Scope>('project');
  const [result, setResult] = useState<ProjectQcPublic | null>(null);
  // 「重新质检」递增；已完成请求键与当前键不一致即视为加载中（派生，避免在 effect 内同步 setState）
  const [rerunNonce, setRerunNonce] = useState(0);
  const [settledKey, setSettledKey] = useState<string | null>(null);

  const requestKey = `${scope}|${currentChapterId ?? ''}|${rerunNonce}`;
  const loading = open && !!projectId && settledKey !== requestKey;

  const openWith = (next: Scope) => {
    setScope(next);
    setSettledKey(null);
    setOpen(true);
  };

  useEffect(() => {
    if (!open || !projectId) return;
    let cancelled = false;
    void (async () => {
      try {
        let report: ProjectQcPublic;
        if (scope === 'chapter' && currentChapterId) {
          const one = await runChapterQc(projectId, currentChapterId);
          const count = (sev: string) => one.findings?.filter((f) => f.severity === sev).length ?? 0;
          report = {
            chapter_count: 1,
            total_findings: one.finding_count,
            error_count: count('error'),
            warning_count: count('warning'),
            info_count: count('info'),
            chapters: [one],
          };
        } else {
          report = await runProjectQc(projectId);
        }
        if (!cancelled) setResult(report);
      } catch (error) {
        if (cancelled) return;
        setResult(null);
        message.error(error instanceof ApiError ? error.message : '质检失败');
      } finally {
        if (!cancelled) setSettledKey(requestKey);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, projectId, scope, currentChapterId, requestKey, message]);

  const groups = useMemo(() => groupQcByChapter(result?.chapters ?? []), [result]);

  return (
    <>
      <Button
        size="small"
        icon={<SafetyCertificateOutlined />}
        disabled={!currentChapterId}
        onClick={() => openWith('chapter')}
      >
        质检
      </Button>
      <Button size="small" icon={<SafetyCertificateOutlined />} onClick={() => openWith('project')}>
        全文质检
      </Button>
      <Drawer
        title="章节质检"
        open={open}
        onClose={() => setOpen(false)}
        width={480}
        extra={
          <Button size="small" loading={loading} onClick={() => setRerunNonce((n) => n + 1)}>
            重新质检
          </Button>
        }
      >
        <Radio.Group
          value={scope}
          onChange={(event) => setScope(event.target.value)}
          className={styles.scope}
        >
          <Radio.Button value="project">全文</Radio.Button>
          <Radio.Button value="chapter" disabled={!currentChapterId}>
            当前章
          </Radio.Button>
        </Radio.Group>
        {loading ? (
          <div className={styles.loading}>
            <Spin />
          </div>
        ) : null}
        {!loading && result ? (
          <Alert
            className={styles.summary}
            type={result.error_count ? 'error' : result.warning_count ? 'warning' : 'success'}
            showIcon
            message={`已检查 ${result.chapter_count} 章：${formatQcSummary({
              error: result.error_count,
              warning: result.warning_count,
              info: result.info_count,
            })}`}
          />
        ) : null}
        {!loading && result && groups.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="未发现问题" />
        ) : null}
        {!loading
          ? groups.map((chapter) => (
              <section key={chapter.chapter_id} className={styles.group}>
                <Typography.Text strong className={styles.groupTitle}>
                  {chapter.chapter_title || '未命名章节'}
                </Typography.Text>
                {(chapter.findings ?? []).map((item) => (
                  <button
                    type="button"
                    key={item.fingerprint}
                    className={styles.issue}
                    onClick={() => {
                      onOpenChapter(chapter.chapter_id);
                      setOpen(false);
                    }}
                  >
                    <span className={styles.issueHead}>
                      <Tag color={QC_SEVERITY_COLOR[item.severity]}>
                        {QC_SEVERITY_LABEL[item.severity]}
                      </Tag>
                      <Typography.Text type="secondary">{qcRuleLabel(item.rule_id)}</Typography.Text>
                    </span>
                    <span className={styles.message}>{item.message}</span>
                    {item.evidence ? (
                      <Typography.Text type="secondary" className={styles.evidence}>
                        {item.evidence}
                      </Typography.Text>
                    ) : null}
                  </button>
                ))}
              </section>
            ))
          : null}
      </Drawer>
    </>
  );
}
