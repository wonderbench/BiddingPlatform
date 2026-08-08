import { Component, type ErrorInfo, type ReactNode } from 'react';

type Props = {
  children: ReactNode;
  onRetry: () => void;
  onError?: (error: Error, info: ErrorInfo) => void;
};

type State = {
  hasError: boolean;
};

/** 捕获 Vditor 渲染异常，提供重新挂载入口 */
export class WriteEditorErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    this.props.onError?.(error, info);
  }

  private handleRetry = () => {
    this.setState({ hasError: false });
    this.props.onRetry();
  };

  render() {
    if (this.state.hasError) {
      return (
        <div style={{ padding: 16 }}>
          <p style={{ marginBottom: 8 }}>编辑器加载失败，请重试。</p>
          <button type="button" onClick={this.handleRetry}>
            重新加载
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
