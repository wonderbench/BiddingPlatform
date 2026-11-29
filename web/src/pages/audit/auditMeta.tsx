import {
  CloudUploadOutlined,
  FileSearchOutlined,
  FileTextOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import type { AuditProjectPublic } from '../../api/client';

export type AuditStatus = AuditProjectPublic['status'];

export const STATUS_LABEL: Record<AuditStatus, { text: string; color: string }> = {
  draft: { text: '待上传招文', color: 'default' },
  parsing: { text: '解析中', color: 'processing' },
  ready_check: { text: '待质检', color: 'warning' },
  checking: { text: '质检中', color: 'processing' },
  done: { text: '已出报告', color: 'success' },
  failed: { text: '失败', color: 'error' },
};

export const STEP_META = [
  {
    title: '上传招标文件',
    desc: '导入招标文件，作为质检对照基准',
    icon: <CloudUploadOutlined />,
    tone: 'is-blue',
  },
  {
    title: '解析招标信息',
    desc: '提取废标点、资格与响应检查框架',
    icon: <FileSearchOutlined />,
    tone: 'is-cyan',
  },
  {
    title: '上传投标文件',
    desc: '上传待审投标稿，选择质检类型',
    icon: <FileTextOutlined />,
    tone: 'is-green',
  },
  {
    title: '获取检查报告',
    desc: '生成风险分级与整改建议报告',
    icon: <SafetyCertificateOutlined />,
    tone: 'is-orange',
  },
];

export function ownerAvatar(nickname: string | null): string {
  const text = (nickname || '用').trim();
  return text.slice(0, 1) || '用';
}

export function formatCreatedAt(iso: string): string {
  return dayjs(iso).format('YYYY-MM-DD HH:mm:ss');
}
