import { Component, type ErrorInfo, type ReactNode } from "react";

import { t } from "../i18n/t";

type Props = { children: ReactNode };
type State = { failed: boolean };

export class RouteErrorBoundary extends Component<Props, State> {
  state: State = { failed: false };

  static getDerivedStateFromError(): State {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error(error, info);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main role="alert">
        <p>{t("app.chunk_failed")}</p>
        <button type="button" onClick={() => window.location.reload()}>
          {t("app.reload")}
        </button>
      </main>
    );
  }
}
