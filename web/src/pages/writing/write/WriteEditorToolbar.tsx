import {
  BookOutlined,
  ClearOutlined,
  CloseOutlined,
  CompressOutlined,
  ExpandOutlined,
  PictureOutlined,
  RedoOutlined,
  TableOutlined,
  UndoOutlined,
} from '@ant-design/icons';
import { Button, Space, Tooltip } from 'antd';
import styles from './WritePage.module.css';

export type EditorToolPanel = 'knowledge' | 'images' | null;

export function WriteEditorToolbar({
  title,
  hasContent,
  writing,
  aiBlocked = false,
  saving,
  fullscreen,
  activePanel,
  canUndo,
  canRedo,
  onRewrite,
  onSave,
  onTogglePanel,
  onClearMedia,
  onInsertTable,
  onUndo,
  onRedo,
  onToggleFullscreen,
  onClose,
}: {
  title: string;
  hasContent: boolean;
  writing: boolean;
  /** dirty / saving / failed 等导致阻断 AI 生成 */
  aiBlocked?: boolean;
  saving: boolean;
  fullscreen: boolean;
  activePanel: EditorToolPanel;
  canUndo: boolean;
  canRedo: boolean;
  onRewrite: () => void;
  onSave: () => void;
  onTogglePanel: (panel: Exclude<EditorToolPanel, null>) => void;
  onClearMedia: () => void;
  onInsertTable: () => void;
  onUndo: () => void;
  onRedo: () => void;
  onToggleFullscreen: () => void;
  onClose: () => void;
}) {
  return (
    <header className={styles.editorHeader}>
      <h2 className={styles.editorTitle} title={title}>
        {title}
      </h2>
      {writing ? (
        <span className={styles.editorStatus}>生成中</span>
      ) : (
        <Button
          size="small"
          className={styles.rewriteBtn}
          disabled={aiBlocked}
          onClick={onRewrite}
        >
          {hasContent ? '重编本段' : '生成本段'}
        </Button>
      )}
      <div className={styles.editorHeaderActions}>
        <Button size="small" type="primary" loading={saving} disabled={writing} onClick={onSave}>
          保存
        </Button>
        <Space size={2} className={styles.toolIcons}>
          <Tooltip title="插入图片">
            <Button
              type="text"
              size="small"
              aria-label="插入图片"
              icon={<PictureOutlined />}
              className={activePanel === 'images' ? styles.toolIconActive : undefined}
              onClick={() => onTogglePanel('images')}
            />
          </Tooltip>
          <Tooltip title="清除图表">
            <Button
              type="text"
              size="small"
              aria-label="清除图表"
              icon={<ClearOutlined />}
              disabled={writing}
              onClick={onClearMedia}
            />
          </Tooltip>
          <Tooltip title="本次生成知识依据">
            <Button
              type="text"
              size="small"
              aria-label="本次生成知识依据"
              icon={<BookOutlined />}
              className={activePanel === 'knowledge' ? styles.toolIconActive : undefined}
              onClick={() => onTogglePanel('knowledge')}
            />
          </Tooltip>
          <Tooltip title="插入表格">
            <Button
              type="text"
              size="small"
              aria-label="插入表格"
              icon={<TableOutlined />}
              disabled={writing}
              onClick={onInsertTable}
            />
          </Tooltip>
          <Tooltip title="撤销">
            <Button
              type="text"
              size="small"
              aria-label="撤销"
              icon={<UndoOutlined />}
              disabled={!canUndo || writing}
              onClick={onUndo}
            />
          </Tooltip>
          <Tooltip title="重做">
            <Button
              type="text"
              size="small"
              aria-label="重做"
              icon={<RedoOutlined />}
              disabled={!canRedo || writing}
              onClick={onRedo}
            />
          </Tooltip>
          <Tooltip title={fullscreen ? '退出全屏' : '全屏切换'}>
            <Button
              type="text"
              size="small"
              aria-label="全屏切换"
              icon={fullscreen ? <CompressOutlined /> : <ExpandOutlined />}
              onClick={onToggleFullscreen}
            />
          </Tooltip>
          <Tooltip title="关闭">
            <Button
              type="text"
              size="small"
              className={styles.editorClose}
              aria-label="关闭编辑面板"
              icon={<CloseOutlined />}
              onClick={onClose}
            />
          </Tooltip>
        </Space>
      </div>
    </header>
  );
}
