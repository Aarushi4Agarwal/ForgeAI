import { AlertTriangle } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode } from "react";

interface ErrorBoundaryProps {
  children: ReactNode;
  /** Changing this key (e.g. the route path) clears a previous error. */
  resetKey?: string;
}

interface ErrorBoundaryState {
  error: Error | null;
}

/**
 * Catches render/effect errors in a page so one broken component shows a
 * readable error instead of freezing the whole application.
 */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("UI error", error, info.componentStack);
  }

  componentDidUpdate(previous: ErrorBoundaryProps): void {
    if (previous.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }

  render(): ReactNode {
    if (!this.state.error) return this.props.children;
    return (
      <div className="flex gap-3 border-l-2 border-coral bg-coral/5 px-5 py-4">
        <AlertTriangle className="mt-0.5 size-4 shrink-0 text-coral" />
        <div>
          <p className="text-sm font-medium text-ink">This page hit an unexpected error</p>
          <p className="mt-1 font-mono text-[12px] text-ink/80">{this.state.error.message}</p>
          <button onClick={() => window.location.reload()} className="mt-3 text-[13px] text-ink underline decoration-brass underline-offset-4">
            Reload the page
          </button>
        </div>
      </div>
    );
  }
}
