import { ArrowUpOutlined } from '@ant-design/icons';
import { Button, Input, Switch } from 'antd';
import { useEffect, useRef, useState } from 'react';
import agentIcon from '../assets/agent.svg';
import { ModelSelect } from './ModelSelect';

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
}

const welcome: ChatMessage = {
  id: 'welcome',
  role: 'assistant',
  text: '你好，我是写标助手。可以问我评分点、目录结构或章节写法。',
};

export function AiAssistantFab() {
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [model, setModel] = useState('p1:deepseek-v4-pro');
  const [useSystemData, setUseSystemData] = useState(true);
  const [messages, setMessages] = useState<ChatMessage[]>([welcome]);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, open]);

  const canSend = Boolean(input.trim()) && !sending;

  const send = async () => {
    const text = input.trim();
    if (!text || sending) return;
    const userMsg: ChatMessage = {
      id: `u-${Date.now()}`,
      role: 'user',
      text,
    };
    setMessages((prev) => [...prev, userMsg]);
    setInput('');
    setSending(true);
    await new Promise((r) => setTimeout(r, 500));
    setMessages((prev) => [
      ...prev,
      {
        id: `a-${Date.now()}`,
        role: 'assistant',
        text: '已收到。当前为演示回复，接入模型后可按项目上下文作答。',
      },
    ]);
    setSending(false);
  };

  return (
    <>
      <button
        type="button"
        className={`ai-fab ${open ? 'is-open' : ''}`}
        onClick={() => setOpen((v) => !v)}
        aria-label="LuRun Agent"
      >
        <img src={agentIcon} alt="" className="ai-fab-icon" />
      </button>

      {open ? (
        <div className="ai-dialog">
          <div className="ai-dialog-head">
            <span>LuRun Agent</span>
            <button
              type="button"
              className="ai-dialog-close"
              onClick={() => setOpen(false)}
              aria-label="关闭"
            >
              ×
            </button>
          </div>
          <div className="ai-dialog-body" ref={listRef}>
            {messages.map((m) => (
              <div
                key={m.id}
                className={`ai-msg ${m.role === 'user' ? 'is-user' : 'is-assistant'}`}
              >
                <div className="ai-msg-text">{m.text}</div>
              </div>
            ))}
          </div>
          <div className="ai-dialog-foot">
            <div className="ai-dialog-composer">
              <Input.TextArea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="输入问题"
                autoSize={{ minRows: 1, maxRows: 5 }}
                variant="borderless"
                onPressEnter={(e) => {
                  if (e.shiftKey) return;
                  e.preventDefault();
                  if (canSend) void send();
                }}
              />
              <Button
                type="primary"
                className={`ai-send-btn ${canSend ? 'is-ready' : 'is-idle'}`}
                shape="circle"
                icon={<ArrowUpOutlined />}
                loading={sending}
                disabled={!canSend}
                onClick={() => void send()}
                aria-label="发送"
              />
            </div>
            <div className="ai-dialog-model-row">
              <label className="ai-system-data-toggle">
                <Switch
                  size="small"
                  checked={useSystemData}
                  onChange={setUseSystemData}
                />
                <span>系统数据</span>
              </label>
              <ModelSelect
                value={model}
                onChange={setModel}
                size="small"
                variant="borderless"
                style={{ width: 168, minWidth: 168 }}
                placeholder="选择模型"
              />
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
