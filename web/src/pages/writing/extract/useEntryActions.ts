import { App } from 'antd';
import { useNavigate } from 'react-router-dom';
import { ApiError, createProject, formatExistingToc, updateProject } from '../../../api/client';
import { coerceBizKey, coerceSubtype, EngineeringIndustry, type EngineeringIndustryType, guessBiz, guessSubtype } from './bizIndustry';
import { readBoqAttachmentText } from './boqAttachment';
import { boqEmptyHintForBiz, partBasisHint, techDirEmptyHint } from './entryOptions';
import type { EntryDraft } from './useEntryDraft';

/** 页面内的轻量动作：创建项目、方案类型识别、字段提取入口、清单附件、已有目录提取 */
export function useEntryActions(
  d: EntryDraft,
  runReExtractStructure: (opts?: {
    refreshScores?: boolean;
    qualityTier?: 'light' | 'quality';
  }) => Promise<void>,
) {
  const navigate = useNavigate();
  const { message } = App.useApp();
  const {
    routeId,
    projectId,
    setProjectId,
    setCreating,
    setCreateReady,
    createLockRef,
    model,
    bizKey,
    setBizKey,
    bizSubtype,
    setBizSubtype,
    bizDetail,
    setBizDetail,
    setDetectedBiz,
    setDetectedSubtype,
    title,
    setTitle,
    fileName,
    extracted,
    setManualDirty,
    setBasis,
    overview,
    boq,
    setBoq,
    boqItems,
    setBoqItems,
    tocText,
    techDirText,
    existingTocText,
    setExistingTocText,
    setExistingTocModalOpen,
    existingTocPaste,
    setExistingTocPaste,
    setExistingTocExtracting,
    setEditing,
  } = d;

  const onCreateProject = async () => {
    if (createLockRef.current || routeId) return;
    if (!bizKey) {
      message.error('请选择工程类别');
      return;
    }
    if (bizKey === EngineeringIndustry.其他 && !bizDetail.trim()) {
      message.error('选择「其他」时须填写具体类别');
      return;
    }
    if (bizKey === EngineeringIndustry.监理检测 && !bizSubtype) {
      message.error('选择「监理检测」时须确认子型');
      return;
    }
    createLockRef.current = true;
    setCreating(true);
    try {
      const project = await createProject({
        title: title.trim() || '未命名方案',
        biz_type: bizKey,
        biz_subtype:
          bizKey === EngineeringIndustry.监理检测 ? bizSubtype || null : null,
        biz_detail:
          bizKey === EngineeringIndustry.其他 ? bizDetail.trim() || null : null,
      });
      setProjectId(project.id);
      setTitle(project.title);
      setBizKey((coerceBizKey(project.biz_type) || EngineeringIndustry.其他) as EngineeringIndustryType);
      setBizSubtype(coerceSubtype(project.biz_subtype) || '');
      setBizDetail(project.biz_detail || '');
      setCreateReady(true);
      navigate(`/bids/${project.id}/extract`, { replace: true });
    } catch (err) {
      createLockRef.current = false;
      const msg = err instanceof ApiError ? err.message : '创建项目失败';
      message.error(msg);
    } finally {
      setCreating(false);
    }
  };

  const selectBiz = (key: EngineeringIndustryType) => {
    setBizKey(key);
    if (key !== EngineeringIndustry.监理检测) setBizSubtype('');
    if (key !== EngineeringIndustry.其他) setBizDetail('');
  };

  const runRecognize = () => {
    if (!fileName && !overview.trim()) {
      message.warning('请先上传招标文件或完成解析');
      return;
    }
    const hint = `${fileName}\n${overview}\n${title}`;
    const guessed = guessBiz(hint);
    const nextSubtype =
      guessed === EngineeringIndustry.监理检测 ? guessSubtype(hint) : '';
    setDetectedBiz(guessed);
    setDetectedSubtype(nextSubtype || null);
    setBizKey(guessed);
    setBizSubtype(nextSubtype);
    const id = projectId || routeId;
    if (id) {
      void updateProject(id, {
        biz_type: guessed,
        biz_subtype: guessed === EngineeringIndustry.监理检测 ? nextSubtype || null : null,
        biz_detail: guessed === EngineeringIndustry.其他 ? bizDetail.trim() || null : null,
      }).catch(() => {
        /* 非阻断：本地已切换 */
      });
    }
    message.success(
      guessed === EngineeringIndustry.监理检测 && nextSubtype
        ? `已识别为「${guessed} / ${nextSubtype}」（系统建议，可改选）`
        : `已识别为「${guessed}」（系统建议，可改选）`,
    );
  };

  const extractField = (field: string) => {
    if (!extracted) {
      message.warning('请先完成解析，或手动编辑补录');
      return;
    }
    if (field === '工程概况') {
      void runReExtractStructure({ qualityTier: 'quality' });
      return;
    }
    if (field === '工程量清单') {
      void runReExtractStructure({ qualityTier: 'light' });
      return;
    }
    if (field === '按技术评分项') {
      void runReExtractStructure({ refreshScores: true });
      return;
    }
    if (field === '按技术标目录要求') {
      message.info(
        techDirText.trim()
          ? '已载入技术标目录模板要求（非招文总目录），可在右侧编辑'
          : tocText.trim()
            ? `${techDirEmptyHint}（招文总目录已抽到 ${tocText.split('\n').filter(Boolean).length} 条，仅供对照）`
            : techDirEmptyHint,
      );
      return;
    }
    if (field === '按已有目录生成') {
      setExistingTocPaste(existingTocText);
      setExistingTocModalOpen(true);
      return;
    }
    if (field === '按分部分项') {
      message.info(
        boq.trim() || boqItems.length
          ? partBasisHint
          : boqEmptyHintForBiz(bizKey || ''),
      );
      return;
    }
    message.info(`${field}可在右侧编辑区手动修改`);
  };

  const onBoqAttachFile = async (file: File) => {
    const result = await readBoqAttachmentText(file);
    if (!result.ok) {
      if (result.reason === 'excel') {
        message.info('请将 Excel 另存为 CSV 或 Markdown 后再上传');
      } else if (result.reason === 'empty') {
        message.warning('附件内容为空');
      } else {
        message.warning('仅支持 .md / .txt / .csv 文本清单');
      }
      return;
    }
    setBoq(result.text);
    setManualDirty(true);
    setBoqItems([]);
    setEditing('boq');
    message.success(`已载入附件「${file.name}」，可编辑后保存补录`);
  };

  const runExistingTocExtract = async () => {
    const id = projectId || routeId;
    if (!id) {
      message.error('项目尚未创建完成');
      return;
    }
    const pasted = existingTocPaste.trim();
    if (!pasted) {
      message.warning('请先粘贴已有目录纯文本');
      return;
    }
    setExistingTocExtracting(true);
    try {
      const result = await formatExistingToc(id, {
        text: pasted,
        model_tier: model === 'expert' ? 'expert' : model === 'flagship' ? 'flagship' : 'standard',
      });
      const md = (result.markdown || result.toc.join('\n')).trim();
      if (!md) {
        message.warning('未解析出目录行，请检查粘贴内容');
        return;
      }
      setExistingTocText(md);
      setExistingTocModalOpen(false);
      setEditing('basis');
      setBasis('按已有目录生成');
      message.success(
        result.source === 'llm' ? '已智能提取并覆盖已有目录' : '已本地清洗并覆盖已有目录',
      );
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '提取已有目录失败';
      message.error(msg);
    } finally {
      setExistingTocExtracting(false);
    }
  };

  return {
    onCreateProject,
    selectBiz,
    runRecognize,
    extractField,
    onBoqAttachFile,
    runExistingTocExtract,
  };
}
