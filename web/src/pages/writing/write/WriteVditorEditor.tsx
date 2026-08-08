import { useEffect, useRef } from 'react';
import Vditor from 'vditor';
import 'vditor/dist/index.css';
import styles from './WritePage.module.css';

/** Step4 正文 Markdown 编辑器（IR 模式，工具栏由外层自定义） */
export function WriteVditorEditor({
  value,
  onChange,
  disabled,
}: {
  value: string;
  onChange: (next: string) => void;
  disabled?: boolean;
}) {
  const hostRef = useRef<HTMLDivElement>(null);
  const vdRef = useRef<Vditor | null>(null);
  const onChangeRef = useRef(onChange);
  const initialValueRef = useRef(value);
  const disabledRef = useRef(disabled);
  onChangeRef.current = onChange;
  disabledRef.current = disabled;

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

    return () => {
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
}
