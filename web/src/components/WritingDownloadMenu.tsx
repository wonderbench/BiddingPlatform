import { DownloadOutlined } from '@ant-design/icons';
import { App, Button, Dropdown } from 'antd';
import {
  downloadChapterFile,
  downloadOutlineFile,
} from '../api/client';

type WritingDownloadMenuProps = {
  projectId: string;
  chapterId?: string | null;
  kind?: 'outline' | 'chapter';
  disabled?: boolean;
};

/** 目录和当前正文共用的双格式受鉴权下载入口。 */
export function WritingDownloadMenu({
  projectId,
  chapterId,
  kind = 'outline',
  disabled = false,
}: WritingDownloadMenuProps) {
  const { message } = App.useApp();
  const chapter = kind === 'chapter';
  const label = chapter ? '下载本章' : '下载目录';

  const download = async (format: 'docx' | 'md') => {
    try {
      if (chapter) {
        if (!chapterId) return;
        await downloadChapterFile(projectId, chapterId, format);
      } else {
        await downloadOutlineFile(projectId, format);
      }
    } catch (error) {
      message.error(error instanceof Error ? error.message : '下载失败');
    }
  };

  return (
    <Dropdown
      menu={{
        items: [
          { key: 'docx', label: 'DOCX 文档', onClick: () => void download('docx') },
          { key: 'md', label: 'Markdown 文件', onClick: () => void download('md') },
        ],
      }}
    >
      <Button
        size="small"
        icon={<DownloadOutlined />}
        disabled={disabled || !projectId || (chapter && !chapterId)}
      >
        {label}
      </Button>
    </Dropdown>
  );
}
