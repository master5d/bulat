import { Button } from "@desops/ui-kit/components/button";
import { Card } from "@desops/ui-kit/components/card";
import { CircleAlert } from "lucide-react";
import { Component, type ReactNode } from "react";

import { ApiError, errorText } from "../api/client";
import { t } from "../i18n/t";

// Card padding of the cockpit is set here once (density 7: p-4 instead of the ui-kit p-6).
export function BlockFrame({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card className="p-4">
      <h2 className="mb-3 text-sm font-semibold text-text-primary">{title}</h2>
      {children}
    </Card>
  );
}

// Error status: color, lucide icon and words together; the words stay primary text, not gray on color.
export function ErrorLine({ error, onRetry }: { error: ApiError; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-text-primary">
      <CircleAlert aria-hidden="true" className="size-4 shrink-0 text-status-critical" />
      <span>{errorText(error)}</span>
      {onRetry !== undefined && (
        <Button type="button" size="sm" variant="outline" onClick={onRetry}>
          {t("block.retry")}
        </Button>
      )}
    </div>
  );
}

export type BlockState<T> = {
  loading: boolean;
  error: ApiError | null;
  data: T | null;
  reload?: () => void;
};

type BlockProps<T> = {
  title: string;
  state: BlockState<T>;
  empty: (data: T) => boolean;
  emptyText: string;
  children: (data: T) => ReactNode;
};

type BodyProps<T> = Omit<BlockProps<T>, "title" | "state"> & { data: T };

// The body is drawn by a component of its own, under the boundary: what it throws while drawing is the boundary's
// to catch, not the block's.
function Body<T>({ data, empty, emptyText, children }: BodyProps<T>) {
  if (empty(data)) return <p className="text-sm text-text-secondary">{emptyText}</p>;
  return <>{children(data)}</>;
}

type BoundaryProps = { onRetry: () => void; children: ReactNode };
type BoundaryState = { failed: boolean };

// parseKopecks, formatDate and formatPercent throw on a value they cannot read, on purpose: such an answer is broken.
// The boundary keeps the failure to its block (D7) and says it in words; the neighbour blocks stand. Retry clears the
// boundary and reads the block again.
class BodyBoundary extends Component<BoundaryProps, BoundaryState> {
  state: BoundaryState = { failed: false };

  static getDerivedStateFromError(): BoundaryState {
    return { failed: true };
  }

  retry = () => {
    this.setState({ failed: false });
    this.props.onRetry();
  };

  render() {
    if (!this.state.failed) return this.props.children;
    return <ErrorLine error={new ApiError(0, "invalid_response", null)} onRetry={this.retry} />;
  }
}

// One wrapper for every block: loading, error in words with a retry button, empty state in words, and a body that
// fails while it is drawn fails alone.
export function Block<T>({ title, state, empty, emptyText, children }: BlockProps<T>) {
  let body: ReactNode;
  if (state.error !== null) {
    body = <ErrorLine error={state.error} onRetry={state.reload} />;
  } else if (state.loading) {
    body = (
      <p role="status" className="text-sm text-text-secondary">
        {t("block.loading")}
      </p>
    );
  } else if (state.data === null) {
    body = <p className="text-sm text-text-secondary">{emptyText}</p>;
  } else {
    body = (
      <BodyBoundary onRetry={() => state.reload?.()}>
        <Body data={state.data} empty={empty} emptyText={emptyText}>
          {children}
        </Body>
      </BodyBoundary>
    );
  }
  return <BlockFrame title={title}>{body}</BlockFrame>;
}
