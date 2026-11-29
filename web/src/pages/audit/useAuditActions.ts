import { Modal, message } from 'antd';
import { useState } from 'react';
import {
  ApiError,
  confirmAuditFramework,
  createAuditProject,
  deleteAuditProject,
  getAuditProject,
  pollJobUntilDone,
  runAuditCheck,
  uploadAuditBid,
  uploadAuditTender,
} from '../../api/client';
import type { AuditCheckType } from './AuditUploadModals';
import type { useAuditProjects } from './useAuditProjects';

type Projects = ReturnType<typeof useAuditProjects>;

/** 质检页写操作：读标、确认框架、上传投标稿、执行质检、删除；含两个上传弹窗的本地状态。 */
export function useAuditActions(p: Projects) {
  const { selected, selectedId, setBusy, mergeProject, setSelectedId, setProjects, refreshList } = p;
  const [createOpen, setCreateOpen] = useState(false);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [bidUploadOpen, setBidUploadOpen] = useState(false);
  const [pendingBidFile, setPendingBidFile] = useState<File | null>(null);
  const [checkTypes, setCheckTypes] = useState<AuditCheckType[]>(['content']);

  const openCreate = () => {
    setPendingFile(null);
    setCreateOpen(true);
  };

  const openBidUpload = () => {
    setPendingBidFile(null);
    setCheckTypes(['content']);
    setBidUploadOpen(true);
  };

  const startReadTender = async () => {
    if (!pendingFile) {
      message.warning('请先上传招标文件');
      return;
    }
    const name = pendingFile.name.replace(/\.[^.]+$/, '') || '未命名质检项目';
    setBusy(true);
    message.loading({ content: '正在解析招标信息…', key: 'parse' });
    try {
      const created = await createAuditProject({ name });
      const uploaded = await uploadAuditTender(created.id, pendingFile);
      mergeProject(uploaded);
      setSelectedId(uploaded.id);
      if (uploaded.extract_job_id) {
        const job = await pollJobUntilDone(uploaded.extract_job_id, { timeoutMs: 300_000 });
        const parsed = await getAuditProject(uploaded.id);
        mergeProject(parsed);
        setCreateOpen(false);
        if (job.status === 'failed') {
          message.error({ content: job.error || '招标信息解析失败', key: 'parse' });
        } else {
          message.success({ content: '招标信息解析完成，请确认检查框架', key: 'parse' });
        }
      } else {
        setCreateOpen(false);
        message.success({ content: '招标信息已上传', key: 'parse' });
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '读标失败';
      message.error({ content: msg, key: 'parse' });
    } finally {
      setBusy(false);
    }
  };

  const confirmFramework = async () => {
    if (!selected) return;
    setBusy(true);
    try {
      const updated = await confirmAuditFramework(selected.id);
      mergeProject(updated);
      message.success('检查框架已确认，可上传投标文件');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '确认失败';
      message.error(msg);
    } finally {
      setBusy(false);
    }
  };

  const uploadBidOnly = async () => {
    if (!selected) return;
    if (!pendingBidFile) {
      message.warning('请先上传投标文件');
      return;
    }
    if (checkTypes.length === 0) {
      message.warning('请至少选择一种质检类型');
      return;
    }
    const id = selected.id;
    setBusy(true);
    try {
      const uploaded = await uploadAuditBid(id, pendingBidFile, checkTypes);
      mergeProject(uploaded);
      setBidUploadOpen(false);
      setPendingBidFile(null);
      message.success('投标文件已上传，可开始质检');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '上传失败';
      message.error(msg);
    } finally {
      setBusy(false);
    }
  };

  const runCheckJob = async () => {
    if (!selected) return;
    const id = selected.id;
    setBusy(true);
    message.loading({ content: '正在执行标书审核…', key: 'check' });
    try {
      const started = await runAuditCheck(id);
      mergeProject(started);
      if (started.check_job_id) {
        const job = await pollJobUntilDone(started.check_job_id, { timeoutMs: 300_000 });
        const done = await getAuditProject(id);
        mergeProject(done);
        if (job.status === 'failed') {
          message.error({ content: job.error || '质检失败', key: 'check' });
        } else {
          message.success({ content: '质检报告已生成', key: 'check' });
        }
      } else {
        const done = await getAuditProject(id);
        mergeProject(done);
        message.success({ content: '质检报告已生成', key: 'check' });
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '质检失败';
      message.error({ content: msg, key: 'check' });
      void refreshList();
    } finally {
      setBusy(false);
    }
  };

  const deleteProject = (id: string) => {
    Modal.confirm({
      title: '删除质检项目',
      content: '删除后不可恢复，是否继续？',
      okType: 'danger',
      onOk: async () => {
        try {
          await deleteAuditProject(id);
          setProjects((prev) => prev.filter((row) => row.id !== id));
          if (selectedId === id) setSelectedId(null);
          message.success('已删除');
        } catch (err) {
          const msg = err instanceof ApiError ? err.message : '删除失败';
          message.error(msg);
        }
      },
    });
  };

  const toggleCheckType = (type: AuditCheckType) => {
    setCheckTypes((prev) =>
      prev.includes(type) ? prev.filter((t) => t !== type) : [...prev, type],
    );
  };

  return {
    createOpen,
    setCreateOpen,
    pendingFile,
    setPendingFile,
    bidUploadOpen,
    setBidUploadOpen,
    pendingBidFile,
    setPendingBidFile,
    checkTypes,
    openCreate,
    openBidUpload,
    startReadTender,
    confirmFramework,
    uploadBidOnly,
    runCheckJob,
    deleteProject,
    toggleCheckType,
  };
}
