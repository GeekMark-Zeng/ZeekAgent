import { Component, type ReactNode, type ErrorInfo } from "react";
import { Button, Glyph } from "../../../packages/design-system/ui";
import { Localized } from "../../../packages/design-system/i18n";
import { reportClientError } from "../../../packages/desktop-bridge/diagnostics";

interface Props {
  children: ReactNode;
  resetKey: string;
}
interface State {
  error: Error | null;
  resetKey: string;
}

export class ViewErrorBoundary extends Component<Props, State> {
  state: State = { error: null, resetKey: this.props.resetKey };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  static getDerivedStateFromProps(props: Props, state: State) {
    return props.resetKey !== state.resetKey
      ? { error: null, resetKey: props.resetKey }
      : null;
  }
  componentDidCatch(error: Error, info: ErrorInfo) {
    reportClientError("react", error, info.componentStack || "");
  }
  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <Localized>
        <section className="view-error" role="alert">
          <Glyph name="warning" size={24} />
          <h2>This view could not be displayed</h2>
          <p>You can reopen this view or switch to another page.</p>
          <pre data-no-i18n>{error.message}</pre>
          <Button icon="refresh" onClick={() => this.setState({ error: null })}>
            Reopen view
          </Button>
          <details>
            <summary>Error details</summary>
            <pre data-no-i18n>{error.stack || error.message}</pre>
          </details>
        </section>
      </Localized>
    );
  }
}
