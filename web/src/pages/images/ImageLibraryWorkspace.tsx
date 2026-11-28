import { App, Tabs } from 'antd';
import { useCallback, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useUnsavedGuard } from '../../hooks/useUnsavedGuard';
import { GalleryLibraryPanel } from './ImageLibraryPage';
import styles from './ImageLibraryWorkspace.module.css';
import { DiagramWorkspace } from './flowchart/DiagramWorkspace';

export function ImageLibraryWorkspace() {
  const { modal } = App.useApp();
  const [params, setParams] = useSearchParams();
  const [diagramDirty, setDiagramDirty] = useState(false);
  useUnsavedGuard(diagramDirty, { message: '流程图有未暂存的修改，离开后将丢失。' });
  const active = params.get('tab') === 'diagram' ? 'diagram' : 'gallery';
  const changeTab = useCallback((tab: string) => {
    setParams((current) => {
      current.set('tab', tab);
      if (tab !== 'diagram') current.delete('project');
      return current;
    });
  }, [setParams]);

  return (
    <div className={styles.page}>
      <Tabs
        className={styles.tabs}
        activeKey={active}
        items={[
          { key: 'gallery', label: '图片库' },
          { key: 'diagram', label: '流程图编辑器' },
        ]}
        onChange={(tab) => {
          if (active === 'diagram' && diagramDirty) {
            modal.confirm({
              title: '放弃未暂存修改？',
              content: '切换到图片库会丢失当前编辑内容。',
              onOk: () => changeTab(tab),
            });
            return;
          }
          changeTab(tab);
        }}
      />
      <div className={styles.content}>
        {active === 'diagram' ? <DiagramWorkspace onDirtyChange={setDiagramDirty} /> : <GalleryLibraryPanel />}
      </div>
    </div>
  );
}
