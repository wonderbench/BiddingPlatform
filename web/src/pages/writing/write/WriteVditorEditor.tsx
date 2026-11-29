import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
} from 'react';
import Vditor from 'vditor';
import { vditorCdnBase } from '../../../utils/vditorCdn';
import 'vditor/dist/index.css';
import { hydrateGalleryAuthImages, sanitizeGalleryBlobMarkdown } from './hydrateGalleryAuthImages';
import styles from './WritePage.module.css';

export type WriteVditorEditorHandle = {
  getSelection(): string;
  replaceSelection(text: string): void;
  getValue(): string;
};

export type WriteEditorSelection = {
  text: string;
  rect: DOMRect | null;
};

/** Step4 正文 Markdown 编辑器（IR 模式，工具栏由外层自定义） */
export const WriteVditorEditor = forwardRef<
  WriteVditorEditorHandle,
  {
    value: string;
    onChange: (next: string) => void;
    disabled?: boolean;
    onSelectionChange?: (sel: WriteEditorSelection | null) => void;
  }
>(function WriteVditorEditor({ value, onChange, disabled, onSelectionChange }, ref) {
  const hostRef = useRef<HTMLDivElement>(null);
  const vdRef = useRef<Vditor | null>(null);
  // Vditor after 回调前禁止 get/set；未就绪时 cleanup 不得调用 destroy
  const readyRef = useRef(false);
  const onChangeRef = useRef(onChange);
  const valueRef = useRef(value);
  const initialValueRef = useRef(value);
  const disabledRef = useRef(disabled);
  const onSelectionChangeRef = useRef(onSelectionChange);
  const revokeHydrateRef = useRef<(() => void) | null>(null);
  onChangeRef.current = onChange;
  valueRef.current = value;
  disabledRef.current = disabled;
  onSelectionChangeRef.current = onSelectionChange;

  useImperativeHandle(
    ref,
    () => ({
      getSelection() {
        if (!readyRef.current) return '';
        try {
          return vdRef.current?.getSelection() ?? '';
        } catch {
          return '';
        }
      },
      replaceSelection(text: string) {
        const vd = vdRef.current;
        if (!vd || !readyRef.current) return;
        try {
          const sel = vd.getSelection();
          if (sel) {
            vd.updateValue(text);
          } else {
            vd.insertValue(text);
          }
          onChangeRef.current(
            hostRef.current
              ? sanitizeGalleryBlobMarkdown(vd.getValue(), hostRef.current)
              : vd.getValue(),
          );
        } catch {
          /* 实例已销毁时忽略 */
        }
      },
      getValue() {
        if (!readyRef.current) return '';
        try {
          const raw = vdRef.current?.getValue() ?? '';
          const host = hostRef.current;
          return host ? sanitizeGalleryBlobMarkdown(raw, host) : raw;
        } catch {
          return '';
        }
      },
    }),
    [],
  );

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    let cancelled = false;
    readyRef.current = false;
    const vd = new Vditor(host, {
      value: initialValueRef.current,
      mode: 'ir',
      // 资源同源托管（构建/开发期由 vite 提供），不依赖 unpkg，内网可用
      cdn: vditorCdnBase(__VDITOR_VERSION__),
      height: '100%',
      placeholder: '在此编辑章节 Markdown 正文…',
      cache: { enable: false },
      toolbar: [],
      toolbarConfig: { hide: true, pin: false },
      preview: {
        hljs: { enable: false },
        math: { engine: 'KaTeX', inlineDigit: false },
      },
      after: () => {
        // StrictMode / 快切：cleanup 已取消则只销毁、不写 ready
        if (cancelled) {
          try {
            vd.destroy();
          } catch {
            /* ignore */
          }
          return;
        }
        readyRef.current = true;
        try {
          if (vd.getValue() !== valueRef.current) {
            vd.setValue(valueRef.current, true);
          }
          if (disabledRef.current) vd.disabled();
          else vd.enable();
        } catch {
          /* ignore */
        }
        // 图库鉴权 URL 需 Bearer；blob 仅写 DOM，不回写 Markdown
        revokeHydrateRef.current?.();
        revokeHydrateRef.current = hydrateGalleryAuthImages(host);
      },
      input: (text) => {
        if (cancelled) return;
        const hostEl = hostRef.current;
        onChangeRef.current(
          hostEl ? sanitizeGalleryBlobMarkdown(text, hostEl) : text,
        );
      },
    });
    vdRef.current = vd;

    const emitSelection = () => {
      const cb = onSelectionChangeRef.current;
      if (!cb) return;
      const editor = vdRef.current;
      if (!editor || !readyRef.current || disabledRef.current || cancelled) {
        cb(null);
        return;
      }
      let text = '';
      try {
        text = editor.getSelection();
      } catch {
        cb(null);
        return;
      }
      if (!text || text.length < 8) {
        cb(null);
        return;
      }
      const winSel = window.getSelection();
      if (!winSel || winSel.rangeCount === 0) {
        cb(null);
        return;
      }
      const anchor = winSel.anchorNode;
      if (anchor && !host.contains(anchor)) {
        cb(null);
        return;
      }
      const rect = winSel.getRangeAt(0).getBoundingClientRect();
      cb({ text, rect: rect.width || rect.height ? rect : null });
    };

    const onMouseUp = () => {
      window.requestAnimationFrame(emitSelection);
    };
    const onKeyUp = (e: KeyboardEvent) => {
      if (
        e.key === 'Shift' ||
        e.key === 'ArrowLeft' ||
        e.key === 'ArrowRight' ||
        e.key === 'ArrowUp' ||
        e.key === 'ArrowDown' ||
        e.key === 'Home' ||
        e.key === 'End'
      ) {
        emitSelection();
      }
    };

    host.addEventListener('mouseup', onMouseUp);
    host.addEventListener('keyup', onKeyUp);

    return () => {
      cancelled = true;
      host.removeEventListener('mouseup', onMouseUp);
      host.removeEventListener('keyup', onKeyUp);
      revokeHydrateRef.current?.();
      revokeHydrateRef.current = null;
      const wasReady = readyRef.current;
      readyRef.current = false;
      vdRef.current = null;
      // 仅就绪实例可安全 destroy；未就绪交由 after 分支销毁，避免空引用白屏
      if (wasReady) {
        try {
          vd.destroy();
        } catch {
          /* ignore */
        }
      }
    };
  }, []);

  useEffect(() => {
    const vd = vdRef.current;
    const host = hostRef.current;
    if (!vd || !readyRef.current || !host) return;
    try {
      // hydrate 后 DOM 里是 blob:，getValue 可能带回 blob；须消毒后再与受控 value 比较
      const current = sanitizeGalleryBlobMarkdown(vd.getValue(), host);
      if (current !== value) {
        vd.setValue(value, true);
        // 切章 / 外部写回：回收旧 blob 并重新鉴权预览
        revokeHydrateRef.current?.();
        revokeHydrateRef.current = hydrateGalleryAuthImages(host);
      }
    } catch {
      /* ignore */
    }
  }, [value]);

  useEffect(() => {
    const vd = vdRef.current;
    if (!vd || !readyRef.current) return;
    try {
      if (disabled) vd.disabled();
      else vd.enable();
    } catch {
      /* ignore */
    }
  }, [disabled]);

  return <div className={styles.vditorHost} ref={hostRef} />;
});
