import { Component, type ErrorInfo, type ReactNode } from "react";

// One part of the page failing to draw must not take the whole Studio with it. Found by clicking "Check" on a model
// file: the answer had another shape than the page expected, the panel threw, and with nothing to catch it React
// removed everything, leaving a blank window with a chat still running behind it.
export class ErrorBoundary extends Component<{ what: string; children: ReactNode; compact?: boolean }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`[${this.props.what}]`, error, info.componentStack);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <div role="alert" className={this.props.compact ? "m-3 rounded-md border border-err/30 bg-err-soft p-3 text-[13px]" : "flex h-full min-h-40 flex-col items-center justify-center gap-3 p-8 text-center text-[13.5px]"}>
        <div className="font-semibold text-fg">{this.props.what} could not be shown.</div>
        <div className="max-w-xl text-muted">
          This is a fault in the Studio's page, not in your data or in a conversation: anything that is running carries on. The detail below helps whoever fixes it.
        </div>
        <code className="max-w-xl select-all break-words rounded bg-code px-2 py-1 text-[11.5px] text-muted">{String(error.message || error)}</code>
        <div className="flex gap-2">
          <button type="button" onClick={() => this.setState({ error: null })} className="rounded-md border border-line-strong px-3 py-1.5 text-[12.5px] font-medium hover:bg-sunken">Try again</button>
          <button type="button" onClick={() => location.reload()} className="rounded-md border border-line-strong px-3 py-1.5 text-[12.5px] font-medium hover:bg-sunken">Reload the Studio</button>
        </div>
      </div>
    );
  }
}
