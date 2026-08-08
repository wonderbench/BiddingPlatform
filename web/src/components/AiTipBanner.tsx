import { Alert } from 'antd';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';

const STORAGE_KEY = 'bp.ai_tip';

function readAiTipEnabled(): boolean {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw == null ? true : raw === '1';
  } catch {
    return true;
  }
}

/** 受个人中心「显示 AI 提示条」偏好控制的顶栏提示。 */
export function AiTipBanner() {
  const [visible, setVisible] = useState(readAiTipEnabled);

  useEffect(() => {
    const sync = () => setVisible(readAiTipEnabled());
    window.addEventListener('storage', sync);
    window.addEventListener('bp-ai-tip-change', sync);
    return () => {
      window.removeEventListener('storage', sync);
      window.removeEventListener('bp-ai-tip-change', sync);
    };
  }, []);

  if (!visible) return null;

  return (
    <Alert
      type="info"
      showIcon
      closable
      style={{ marginBottom: 12 }}
      message={
        <span>
          AI 写作会消耗 Token；模型与密钥请在{' '}
          <Link to="/settings/ai">AI 设置</Link> 配置。可在{' '}
          <Link to="/account">个人中心</Link> 关闭本提示。
        </span>
      }
      onClose={() => {
        try {
          localStorage.setItem(STORAGE_KEY, '0');
        } catch {
          /* ignore */
        }
        setVisible(false);
        window.dispatchEvent(new Event('bp-ai-tip-change'));
      }}
    />
  );
}
