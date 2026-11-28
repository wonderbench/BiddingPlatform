import { CopyOutlined, DeleteOutlined, PictureOutlined, UnorderedListOutlined } from '@ant-design/icons';
import { App, Button, Dropdown } from 'antd';
import { useNavigate } from 'react-router-dom';
import type { Key } from 'react';
import { WritingDownloadMenu } from '../../../components/WritingDownloadMenu';
import { flattenOutlineNodes, type OutlineNodePublic } from '../../../api/client';
import styles from './WritePage.module.css';
import { WriteQcPanel } from './WriteQcPanel';
import { WriteStatsBar } from './WriteStatsBar';
import { WriteTerminologyPanel } from './WriteTerminologyPanel';
import type { ChapterPublic } from '../../../api/client';

type Props = {
  projectId: string;
  projectTitle: string;
  tree: OutlineNodePublic[];
  stats: Parameters<typeof WriteStatsBar>[0]['stats'];
  drawerChapter: ChapterPublic | null;
  chapterByNode: Map<string, ChapterPublic>;
  keysToShowLevel: (maxVisibleLevel: number) => string[];
  onExpandedKeysChange: (keys: Key[]) => void;
  onCopyOutline: () => void;
  onSupplementImages: () => void;
  onOpenLeaf: (nodeId: string) => void;
};

/** 标题 + 工具条（层级/复制/下载/插图/质检/术语）+ 进度统计 */
export function WriteHead(p: Props) {
  const { modal } = App.useApp();
  const navigate = useNavigate();
  const id = p.projectId;
  return (
    <div className={styles.writeHead}>
      <div className={styles.writeHeadLeft}>
        <h1 className={styles.writeTitle}>{p.projectTitle || '方案正文'}</h1>
        <div className={styles.toolbar}>
          <Dropdown
            menu={{
              items: [
                {
                  key: 'expand',
                  label: '展示全部',
                  onClick: () =>
                    p.onExpandedKeysChange(flattenOutlineNodes(p.tree).map((n) => n.id)),
                },
                {
                  key: 'collapse',
                  label: '折叠全部',
                  onClick: () => p.onExpandedKeysChange([]),
                },
                {
                  key: 'l2',
                  label: '展示二级',
                  onClick: () => p.onExpandedKeysChange(p.keysToShowLevel(2)),
                },
                {
                  key: 'l3',
                  label: '展示三级',
                  onClick: () => p.onExpandedKeysChange(p.keysToShowLevel(3)),
                },
              ],
            }}
          >
            <Button size="small" icon={<UnorderedListOutlined />}>
              层级操作
            </Button>
          </Dropdown>
          <Button size="small" icon={<CopyOutlined />} onClick={p.onCopyOutline}>
            复制目录
          </Button>
          <WritingDownloadMenu projectId={id} chapterId={p.drawerChapter?.id} kind="chapter" />
          <Button
            size="small"
            icon={<DeleteOutlined />}
            onClick={() =>
              modal.confirm({
                title: '删除目录？',
                content: '正文步不直接删除目录。请回「生成方案目录」管理树结构。',
                okText: '去目录',
                onOk: () => navigate(`/bids/${id}/outline`),
              })
            }
          >
            删除目录
          </Button>
          <Button size="small" icon={<PictureOutlined />} onClick={p.onSupplementImages}>
            补充插图
          </Button>
          <WriteQcPanel
            projectId={id}
            currentChapterId={p.drawerChapter?.id}
            onOpenChapter={(chapterId) => {
              for (const [nodeId, ch] of p.chapterByNode) {
                if (ch.id === chapterId) {
                  p.onOpenLeaf(nodeId);
                  return;
                }
              }
            }}
          />
          <WriteTerminologyPanel projectId={id} currentChapterId={p.drawerChapter?.id} />
        </div>
      </div>
      <WriteStatsBar stats={p.stats} />
    </div>
  );
}
