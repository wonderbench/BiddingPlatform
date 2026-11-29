import { App, Button } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ApiError,
  confirmWrite,
  createAuditFromWriting,
  downloadExportFile,
  fetchProject,
  getExportPreflight,
  getExportPrefs,
  listProjectExports,
  pollExportUntilDone,
  startProjectExport,
  updateExportPrefs,
  waitJobTerminalViaSse,
  type ExportOptions,
  type ExportPreflightPublic,
  type ExportProfile,
  type ExportPublic,
} from '../../api/client';
import type { HeadingStylesOptions } from '../../api/generated/models/headingStylesOptions';
import type { TableStyleOptions } from '../../api/generated/models/tableStyleOptions';
import { StickyActions } from '../../components/StickyActions';
import { WorkspaceHeader } from '../../components/WorkspaceHeader';
import { ExportResultPanel } from './ExportResultPanel';
import { ExportSettingsPanel } from './ExportSettingsPanel';
import { PROFILE_META } from './exportPresets';
import { canStartExport } from '../../utils/qcFindings';
import styles from './ExportPage.module.css';

function deepMergeOptions(prev: ExportOptions, patch: Partial<ExportOptions>): ExportOptions {
  const next: ExportOptions = { ...prev, ...patch };
  if (patch.heading_styles) {
    const merged: HeadingStylesOptions = { ...prev.heading_styles };
    (['h1', 'h2', 'h3'] as const).forEach((key) => {
      if (patch.heading_styles?.[key]) {
        merged[key] = { ...prev.heading_styles?.[key], ...patch.heading_styles[key] };
      }
    });
    next.heading_styles = merged;
  }
  if (patch.table_style) {
    next.table_style = {
      ...(prev.table_style as TableStyleOptions | undefined),
      ...patch.table_style,
    };
  }
  return next;
}

export function ExportPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const [exporting, setExporting] = useState(false);
  const [startingAudit, setStartingAudit] = useState(false);
  const [savingPrefs, setSavingPrefs] = useState(false);
  const [options, setOptions] = useState<ExportOptions>(PROFILE_META.normal.defaults);
  const [history, setHistory] = useState<ExportPublic[]>([]);
  const [preflight, setPreflight] = useState<ExportPreflightPublic | null>(null);
  const [preflightLoading, setPreflightLoading] = useState(true);
  const [preflightFailed, setPreflightFailed] = useState(false);
  const [projectTitle, setProjectTitle] = useState('');
  const [saveAsPrefs, setSaveAsPrefs] = useState(true);
  const [allowImagePlaceholder, setAllowImagePlaceholder] = useState(false);
  const [acknowledgeQcErrors, setAcknowledgeQcErrors] = useState(false);

  const profile = (options.profile ?? 'normal') as ExportProfile;

  const applyProfile = useCallback((next: ExportProfile) => {
    setOptions((prev) => {
      const defaults = PROFILE_META[next].defaults;
      return {
        ...defaults,
        // 边距/行距/标题/表色跟预设走；仅保留页码与目录类偏好
        page_numbers: prev.page_numbers ?? true,
        page_number_align: prev.page_number_align ?? defaults.page_number_align,
        page_number_format: prev.page_number_format ?? defaults.page_number_format,
        toc_max_level: prev.toc_max_level ?? defaults.toc_max_level,
        toc_leader: prev.toc_leader ?? defaults.toc_leader,
        include_static_toc: prev.include_static_toc ?? defaults.include_static_toc,
      };
    });
  }, []);

  /** 覆盖本项目历史偏好，整表恢复当前方案正式默认（宋体正文+黑体章题等） */
  const restoreFormalDefaults = useCallback(() => {
    const defaults = PROFILE_META[profile].defaults;
    setOptions({
      ...defaults,
      heading_styles: {
        h1: { ...defaults.heading_styles?.h1 },
        h2: { ...defaults.heading_styles?.h2 },
        h3: { ...defaults.heading_styles?.h3 },
      },
      table_style: { ...defaults.table_style },
    });
    message.success('已恢复正式默认版式（可再点「仅保存偏好」写入项目）');
  }, [message, profile]);

  const patchOptions = useCallback((patch: Partial<ExportOptions>) => {
    setOptions((prev) => deepMergeOptions(prev, patch));
  }, []);

  // 切换项目时在渲染期回到预检加载态，避免在 effect 里同步 setState
  const [prevId, setPrevId] = useState(id);
  if (id !== prevId) {
    setPrevId(id);
    setPreflightLoading(true);
    setPreflightFailed(false);
  }

  const fetchMeta = useCallback(async () => {
    if (!id) return;
    const errors: string[] = [];
    try {
      const prefs = await getExportPrefs(id);
      // 旧 prefs 缺嵌套字段时用默认补齐，再浅合并顶层
      setOptions(deepMergeOptions(PROFILE_META.normal.defaults, prefs.options ?? {}));
    } catch (err) {
      errors.push(err instanceof ApiError ? err.message : '加载导出偏好失败');
    }
    try {
      const list = await listProjectExports(id);
      setHistory(list.items);
    } catch (err) {
      errors.push(err instanceof ApiError ? err.message : '加载导出历史失败');
    }
    try {
      const gate = await getExportPreflight(id);
      setPreflight(gate);
      setPreflightFailed(false);
    } catch (err) {
      setPreflight(null);
      setPreflightFailed(true);
      errors.push(err instanceof ApiError ? err.message : '加载导出预检失败');
    } finally {
      setPreflightLoading(false);
    }
    try {
      const project = await fetchProject(id);
      setProjectTitle(project.title || '');
    } catch (err) {
      errors.push(err instanceof ApiError ? err.message : '加载项目失败');
    }
    if (errors.length) {
      message.error(errors[0]);
    }
  }, [id, message]);

  const reloadMeta = useCallback(async () => {
    if (!id) return;
    setPreflightLoading(true);
    setPreflightFailed(false);
    await fetchMeta();
  }, [id, fetchMeta]);

  useEffect(() => {
    // 经微任务调度，保证 setState 发生在异步回调而非 effect 同步段
    void Promise.resolve().then(fetchMeta).catch((err) => {
      message.error(err instanceof ApiError ? err.message : '加载导出信息失败');
    });
  }, [fetchMeta, message]);

  const startExport = useCallback(async () => {
    if (!id) return;
    if (preflightLoading || preflightFailed || !preflight) {
      message.warning('导出预检未完成，请稍后重试');
      return;
    }
    const imageIssues = preflight.image_issues ?? [];
    const hasImageIssues = imageIssues.length > 0;
    const qcErrorCount = preflight.qc_error_count ?? 0;
    const baseReady = Boolean(
      preflight.checks?.find((c) => c.id === 'outline')?.ok &&
        preflight.checks?.find((c) => c.id === 'content')?.ok,
    );
    if (
      !canStartExport({
        canExport: preflight.can_export ?? true,
        baseReady,
        imageIssueCount: imageIssues.length,
        allowImagePlaceholder,
        qcErrorCount,
        acknowledgeQcErrors,
      })
    ) {
      message.warning(
        hasImageIssues && !allowImagePlaceholder
          ? '存在失效图片，请勾选确认以占位符导出'
          : qcErrorCount > 0 && !acknowledgeQcErrors
            ? '存在严重质检问题，请处理或确认「仍要导出」'
            : '请先完成目录与至少一个章节正文',
      );
      return;
    }
    setExporting(true);
    try {
      try {
        await confirmWrite(id);
      } catch (err) {
        if (err instanceof ApiError && err.code !== 40062) {
          throw err;
        }
      }
      const {
        export_id: exportId,
        job_id: jobId,
        export_ids: exportIds,
      } = await startProjectExport(id, {
        options,
        blind_mode: Boolean(options.blind_mode),
        save_as_prefs: saveAsPrefs,
        allow_image_placeholder: allowImagePlaceholder && hasImageIssues,
        acknowledge_qc_errors: acknowledgeQcErrors && qcErrorCount > 0,
      });
      message.info('正在生成 DOCX…');
      try {
        await waitJobTerminalViaSse(jobId);
      } catch {
        /* 回退轮询 */
      }
      const result = await pollExportUntilDone(exportId);
      if (result.status === 'failed') {
        message.error(result.error || '导出失败');
        return;
      }
      const fileCount = exportIds && exportIds.length > 1 ? exportIds.length : 1;
      message.success(
        fileCount > 1
          ? `导出完成，共 ${fileCount} 个分册，可在历史中分别下载`
          : '导出完成，可点击下载',
      );
      const list = await listProjectExports(id);
      setHistory(list.items);
      const gate = await getExportPreflight(id);
      setPreflight(gate);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '导出失败');
    } finally {
      setExporting(false);
    }
  }, [
    acknowledgeQcErrors,
    allowImagePlaceholder,
    id,
    message,
    options,
    preflight,
    preflightFailed,
    preflightLoading,
    saveAsPrefs,
  ]);

  const savePrefsOnly = useCallback(async () => {
    if (!id) return;
    setSavingPrefs(true);
    try {
      const saved = await updateExportPrefs(id, options);
      setOptions(deepMergeOptions(PROFILE_META.normal.defaults, saved.options ?? {}));
      const gate = await getExportPreflight(id);
      setPreflight(gate);
      setPreflightFailed(false);
      message.success('已保存导出偏好');
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '保存失败');
    } finally {
      setSavingPrefs(false);
    }
  }, [id, message, options]);

  const startAudit = useCallback(async () => {
    if (!id) return;
    setStartingAudit(true);
    try {
      const created = await createAuditFromWriting(id);
      message.success('已发起质检，正在跳转…');
      navigate(`/audit?id=${encodeURIComponent(created.id)}`);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : '发起质检失败');
    } finally {
      setStartingAudit(false);
    }
  }, [id, message, navigate]);

  const onDownload = useCallback(
    async (row: ExportPublic) => {
      try {
        await downloadExportFile(row.id, `${projectTitle || '投标文件'}.docx`);
      } catch (err) {
        message.error(err instanceof ApiError ? err.message : '下载失败');
      }
    },
    [message, projectTitle],
  );

  return (
    <div className="workspace-page">
      <WorkspaceHeader bidId={id} />

      <div className="workspace-body">
        <div className={styles.layoutGrid}>
          <ExportSettingsPanel
            profile={profile}
            options={options}
            preflight={preflight}
            preflightLoading={preflightLoading}
            preflightFailed={preflightFailed}
            saveAsPrefs={saveAsPrefs}
            allowImagePlaceholder={allowImagePlaceholder}
            acknowledgeQcErrors={acknowledgeQcErrors}
            exporting={exporting}
            savingPrefs={savingPrefs}
            onApplyProfile={applyProfile}
            onRestoreFormalDefaults={restoreFormalDefaults}
            onPatchOptions={patchOptions}
            onSaveAsPrefsChange={setSaveAsPrefs}
            onAllowImagePlaceholderChange={setAllowImagePlaceholder}
            onAcknowledgeQcErrorsChange={setAcknowledgeQcErrors}
            onStartExport={() => void startExport()}
            onSavePrefsOnly={() => void savePrefsOnly()}
            onRetryPreflight={() => void reloadMeta()}
          />
          <ExportResultPanel
            history={history}
            preflight={preflight}
            onDownload={(row) => void onDownload(row)}
          />
        </div>
      </div>

      <StickyActions
        onPrev={() => navigate(`/bids/${id}/write`)}
        right={
          <Button loading={startingAudit} onClick={() => void startAudit()}>
            发起质检
          </Button>
        }
      />
    </div>
  );
}
