import { Component, ErrorInfo, ReactNode } from "react";

interface Props {
  children: ReactNode;
  // Changing this (e.g. the current page) clears a shown error.
  resetKey?: unknown;
}

interface State {
  error: Error | null;
}

// Keeps one broken screen from blanking the whole app: it shows a message
// and a way back, and the rest of the app (sidebar, chat) keeps working.
export default class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Screen failed to render", error, info.componentStack);
  }

  componentDidUpdate(prev: Props) {
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="card error-screen" role="alert">
        <h2>This page hit a problem</h2>
        <p>Nothing was lost. Reload to try again, or pick another page from the menu.</p>
        <button type="button" onClick={() => window.location.reload()}>
          Reload
        </button>
      </div>
    );
  }
}
