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
  const onChangeRef = useRef(onChange);
  const initialValueRef = useRef(value);
  const disabledRef = useRef(disabled);
  const onSelectionChangeRef = useRef(onSelectionChange);
  onChangeRef.current = onChange;
  disabledRef.current = disabled;
  onSelectionChangeRef.current = onSelectionChange;

  useImperativeHandle(
    ref,
    () => ({
      getSelection() {
        return vdRef.current?.getSelection() ?? '';
      },
      replaceSelection(text: string) {
        const vd = vdRef.current;
        if (!vd) return;
        const sel = vd.getSelection();
        if (sel) {
          vd.updateValue(text);
        } else {
          vd.insertValue(text);
        }
        onChangeRef.current(vd.getValue());
      },
      getValue() {
        return vdRef.current?.getValue() ?? '';
      },
    }),
    [],
  );

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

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
        if (disabledRef.current) vd.disabled();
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
      if (!editor || disabledRef.current) {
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
      vd.destroy();
      vdRef.current = null;
    };
  }, []);

  useEffect(() => {
    const vd = vdRef.current;
    if (!vd) return;
    if (vd.getValue() !== value) {
      vd.setValue(value, true);
    }
  }, [value]);

  useEffect(() => {
    const vd = vdRef.current;
    if (!vd) return;
    if (disabled) vd.disabled();
    else vd.enable();
  }, [disabled]);

  return <div className={styles.vditorHost} ref={hostRef} />;
});
