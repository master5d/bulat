import { useCallback, useRef, useState } from "react";
import { useSearchParams } from "react-router";

import { ApiError, errorText } from "../api/client";
import { useApi } from "../api/use-api";
import { Block } from "../components/block";
import { StatusBadge, type StatusTone } from "../components/status-badge";
import { Tabs } from "../components/tabs";
import { t } from "../i18n/t";
import { actorText } from "../lib/actor";
import { formatDate } from "../lib/format";
import { type DayPlanPayload, DayPlanView } from "./day-plan-view";
import { DecisionActions, type DecisionStatus } from "./decision-actions";

export type Decision = {
  id: string;
  action: string;
  status: DecisionStatus;
  proposed_by: string;
  reason: string;
  payload?: unknown;
  source_doc: string | null;
  created_at: string;
  expires_at: string;
  decided_by: string | null;
  decided_at: string | null;
  note: string | null;
  error: string | null;
};

type ActionInfo = { name: string; title: string };
type Filter = DecisionStatus | "all";

const FILTERS: Filter[] = ["pending", "approved", "rejected", "expired", "failed", "all"];

const TONE: Record<DecisionStatus, StatusTone> = {
  pending: "warning",
  approved: "good",
  rejected: "neutral",
  expired: "neutral",
  failed: "critical",
};

// Timestamps arrive as ISO date-times; the screen names the calendar day.
function dayOf(iso: string): string {
  return formatDate(iso.slice(0, 10));
}

const ITEM = "flex flex-col gap-1 py-3 first:pt-0 last:pb-0";
// The decision opened by its link: a rule of the primary token on its left and the focus ring of the kit.
const OPENED = `${ITEM} border-l-2 border-primary pl-3 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary`;

type ItemProps = {
  decision: Decision;
  title: string;
  opened: boolean;
  itemRef?: (node: HTMLLIElement | null) => void;
  onDone: () => void;
};

function DecisionItem({ decision, title, opened, itemRef, onDone }: ItemProps) {
  return (
    <li
      ref={itemRef}
      tabIndex={opened ? -1 : undefined}
      aria-current={opened ? "true" : undefined}
      className={opened ? OPENED : ITEM}
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <StatusBadge tone={TONE[decision.status]} label={t(`decisions.status.${decision.status}`)} />
        <span className="text-sm font-medium text-text-primary">{title}</span>
      </div>
      <p className="text-sm text-text-primary">{t("decisions.reason", { reason: decision.reason })}</p>
      <p className="flex flex-wrap gap-x-4 text-sm text-text-secondary">
        <span>{t("decisions.proposed_by", { who: actorText(decision.proposed_by) })}</span>
        <span>
          {decision.source_doc === null ? t("decisions.no_source") : t("decisions.source", { source: decision.source_doc })}
        </span>
        <span>{t("decisions.expires", { date: dayOf(decision.expires_at) })}</span>
      </p>
      {decision.decided_by !== null && decision.decided_at !== null && (
        <p className="text-sm text-text-secondary">
          {t("decisions.decided", { who: actorText(decision.decided_by), date: dayOf(decision.decided_at) })}
        </p>
      )}
      {decision.note !== null && (
        <p className="text-sm text-text-primary">{t("decisions.note_value", { note: decision.note })}</p>
      )}
      {decision.error !== null && (
        <p className="text-sm text-text-primary">
          {t("decisions.error", { error: errorText(new ApiError(0, decision.error, null)) })}
        </p>
      )}
      {decision.action === "task.plan_day" && decision.payload != null && (
        <DayPlanView payload={decision.payload as DayPlanPayload} />
      )}
      {decision.status === "pending" && <DecisionActions decision={decision} onDone={onDone} />}
    </li>
  );
}

// The decision list from the server, filtered by status; pending first by default. The decision of ?id= (the open
// link of the morning queue) is marked in the list and takes the focus once, when the list first shows it; an id the
// list does not hold leaves the page as usual.
export function DecisionsPage() {
  const [filter, setFilter] = useState<Filter>("pending");
  const [params] = useSearchParams();
  const openedId = params.get("id");
  const focused = useRef<string | null>(null);
  const focusOpened = useCallback(
    (node: HTMLLIElement | null) => {
      if (node === null || openedId === null || focused.current === openedId) return;
      focused.current = openedId;
      node.focus();
    },
    [openedId],
  );
  const decisions = useApi<Decision[]>(filter === "all" ? "/decisions" : `/decisions?status=${filter}`);
  const actions = useApi<ActionInfo[]>("/actions");
  // Without /actions the action code stands in for its title: the list stays usable.
  const titles = new Map((actions.data ?? []).map((action) => [action.name, action.title]));

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-lg font-semibold text-text-primary">{t("decisions.title")}</h1>
      <Tabs
        label={t("decisions.filter_label")}
        items={FILTERS.map((id) => ({ id, label: t(`decisions.tab.${id}`) }))}
        value={filter}
        onChange={setFilter}
      />
      <Block
        title={t(`decisions.tab.${filter}`)}
        state={decisions}
        empty={(list) => list.length === 0}
        emptyText={t("decisions.empty")}
      >
        {(list) => (
          <ul className="divide-y divide-surface-variant">
            {list.map((decision) => (
              <DecisionItem
                key={decision.id}
                decision={decision}
                title={titles.get(decision.action) ?? decision.action}
                opened={decision.id === openedId}
                itemRef={decision.id === openedId ? focusOpened : undefined}
                onDone={decisions.reload}
              />
            ))}
          </ul>
        )}
      </Block>
    </div>
  );
}
