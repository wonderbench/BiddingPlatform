import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
} from 'react';
import Vditor from 'vditor';
import 'vditor/dist/index.css';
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
  // Vditor after 回调前禁止 get/set/destroy，否则会白屏
  const readyRef = useRef(false);
  const onChangeRef = useRef(onChange);
  const valueRef = useRef(value);
  const initialValueRef = useRef(value);
  const disabledRef = useRef(disabled);
  const onSelectionChangeRef = useRef(onSelectionChange);
  onChangeRef.current = onChange;
  valueRef.current = value;
  disabledRef.current = disabled;
  onSelectionChangeRef.current = onSelectionChange;

  useImperativeHandle(
    ref,
    () => ({
      getSelection() {
        if (!readyRef.current) return '';
        return vdRef.current?.getSelection() ?? '';
      },
      replaceSelection(text: string) {
        const vd = vdRef.current;
        if (!vd || !readyRef.current) return;
        const sel = vd.getSelection();
        if (sel) {
          vd.updateValue(text);
        } else {
          vd.insertValue(text);
        }
        onChangeRef.current(vd.getValue());
      },
      getValue() {
        if (!readyRef.current) return '';
        return vdRef.current?.getValue() ?? '';
      },
    }),
    [],
  );

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    readyRef.current = false;
    const vd = new Vditor(host, {
      value: initialValueRef.current,
      mode: 'ir',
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
        readyRef.current = true;
        // after 前外部 value 可能已变，就绪后补一次同步
        if (vd.getValue() !== valueRef.current) {
          vd.setValue(valueRef.current, true);
        }
        if (disabledRef.current) vd.disabled();
        else vd.enable();
      },
      input: (text) => {
        onChangeRef.current(text);
      },
    });
    vdRef.current = vd;

    const emitSelection = () => {
      const cb = onSelectionChangeRef.current;
      if (!cb) return;
      const editor = vdRef.current;
      if (!editor || !readyRef.current || disabledRef.current) {
        cb(null);
        return;
      }
      const text = editor.getSelection();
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
      host.removeEventListener('mouseup', onMouseUp);
      host.removeEventListener('keyup', onKeyUp);
      // 未就绪时 destroy 会触发内部空引用
      if (readyRef.current) {
        try {
          vd.destroy();
        } catch {
          /* ignore */
        }
      }
      readyRef.current = false;
      vdRef.current = null;
    };
  }, []);

  useEffect(() => {
    const vd = vdRef.current;
    if (!vd || !readyRef.current) return;
    if (vd.getValue() !== value) {
      vd.setValue(value, true);
    }
  }, [value]);

  useEffect(() => {
    const vd = vdRef.current;
    if (!vd || !readyRef.current) return;
    if (disabled) vd.disabled();
    else vd.enable();
  }, [disabled]);

  return <div className={styles.vditorHost} ref={hostRef} />;
});
