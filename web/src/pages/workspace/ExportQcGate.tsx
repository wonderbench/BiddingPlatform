import { Alert, Checkbox } from 'antd';
import styles from './ExportPage.module.css';

type Props = {
  qcErrorCount: number;
  message?: string;
  acknowledged: boolean;
  onAcknowledgedChange: (checked: boolean) => void;
};

/** 导出预检：全文质检存在严重问题时，须显式勾选「仍要导出」才可继续（后端同样校验并留痕）。 */
export function ExportQcGate({ qcErrorCount, message, acknowledged, onAcknowledgedChange }: Props) {
  if (qcErrorCount <= 0) return null;
  return (
    <Alert
      className={styles.gateAlert}
      type="error"
      showIcon
      message={message || `全文质检发现严重问题 ${qcErrorCount} 处`}
      description={
        <div>
          <p>请回到撰写页使用「全文质检」逐项处理；确认风险后也可继续导出，操作将记入审计日志。</p>
          <Checkbox checked={acknowledged} onChange={(e) => onAcknowledgedChange(e.target.checked)}>
            仍要导出
          </Checkbox>
        </div>
      }
    />
  );
}
