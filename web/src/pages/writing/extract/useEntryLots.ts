import { App } from 'antd';
import { patchParseResult } from '../../../api/client';
import { buildOverviewPayload } from './entryPayload';
import type { EntryDraft } from './useEntryDraft';

/** 多标段：改选确认与标段落盘 */
export function useEntryLots(d: EntryDraft) {
  const { message, modal } = App.useApp();
  const {
    routeId,
    projectId,
    parseRevision,
    setParseRevision,
    lots,
    selectedLotId,
    setSelectedLotId,
    lotLocked,
    setLotLocked,
    lotRules,
    setLotModalOpen,
    lotPick,
    setLotPick,
  } = d;

  const openLotModal = (reselect: boolean) => {
    if (lots.length < 2) {
      message.info('当前招文未识别到多个标段');
      return;
    }
    if (reselect) {
      modal.confirm({
        title: '更换写作标段',
        content: lotLocked
          ? '标段已锁定。更换将回退到解析步骤，并作废已保存的规划、目录与正文。确认继续？'
          : '改选后仅按新标段重新过滤工程量清单展示。确认继续？',
        okText: '继续选择',
        onOk: () => {
          setLotPick(selectedLotId || lots[0]?.id || null);
          setLotModalOpen(true);
        },
      });
      return;
    }
    setLotPick(selectedLotId || lots[0]?.id || null);
    setLotModalOpen(true);
  };

  const confirmLotSelection = async () => {
    if (!lotPick) {
      message.warning('请选择一个标段');
      return;
    }
    const lot = lots.find((l) => l.id === lotPick);
    setSelectedLotId(lotPick);
    setLotModalOpen(false);
    const id = projectId || routeId;
    if (id) {
      try {
        const saved = await patchParseResult(id, {
          overview: {
            ...buildOverviewPayload(d),
            selected_lot_id: lotPick,
            lots,
            lot_rules: lotRules || null,
          },
          expected_revision: parseRevision,
          relock_lot: lotLocked && lotPick !== selectedLotId,
        });
        setParseRevision(saved.revision ?? parseRevision);
        if (lotLocked && lotPick !== selectedLotId) {
          setLotLocked(false);
        }
      } catch {
        /* 本地已选，下次保存会带上 */
      }
    }
    message.success(
      lot
        ? lotLocked && lotPick !== selectedLotId
          ? `已改选「${lot.name}」，下游规划/目录/正文已回退`
          : `已选择「${lot.name}」：清单按对应附件过滤`
        : '已保存标段选择',
    );
  };

  return { openLotModal, confirmLotSelection };
}
