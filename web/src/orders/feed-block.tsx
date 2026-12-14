import { useApi } from "../api/use-api";
import { Block } from "../components/block";
import { StatusBadge, type StatusTone } from "../components/status-badge";
import { DecisionActions, type DecisionStatus } from "../decisions/decision-actions";
import { hasKey, t } from "../i18n/t";
import { actorText } from "../lib/actor";

export type FeedItem = {
  kind: "decision" | "journal";
  at: string;
  actor: string;
  action: string;
  title: string;
  status: DecisionStatus | null;
  decision_id: string | null;
  entity: string | null;
  entity_id: string | null;
};

const DECISION_TONE: Record<DecisionStatus, StatusTone> = {
  pending: "warning",
  approved: "good",
  rejected: "neutral",
  expired: "neutral",
  failed: "critical",
};

const moment = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "long",
  hour: "2-digit",
  minute: "2-digit",
});

// The feed moment is a point in time: it is shown in the time zone of the browser that reads the cockpit.
export function feedTime(at: string): string {
  return moment.format(new Date(at));
}

function entityText(entity: string): string {
  const key = `feed.entity.${entity}`;
  return hasKey(key) ? t(key) : entity;
}

function Outcome({ item, onDone }: { item: FeedItem; onDone: () => void }) {
  if (item.kind === "decision" && item.status !== null) {
    return (
      <div className="flex flex-col gap-1">
        <StatusBadge tone={DECISION_TONE[item.status]} label={t(`decisions.status.${item.status}`)} />
        {item.status === "pending" && item.decision_id !== null && (
          <DecisionActions decision={{ id: item.decision_id }} onDone={onDone} />
        )}
      </div>
    );
  }
  if (item.entity === null) return null;
  return <span className="text-sm text-text-primary">{t("feed.changed", { entity: entityText(item.entity) })}</span>;
}

// The feed is shown exactly in the server order (pending decisions first, then the journal newest first): the
// client never sorts it, otherwise a limit on the server could cut a pending decision away.
export function FeedBlock({ orderId }: { orderId: string }) {
  const feed = useApi<FeedItem[]>(`/orders/${orderId}/feed`);
  return (
    <section aria-label={t("feed.title")} className="min-w-0">
      <Block title={t("feed.title")} state={feed} empty={(list) => list.length === 0} emptyText={t("feed.empty")}>
        {(list) => (
          <ul aria-label={t("feed.title")} className="divide-y divide-surface-variant">
            {list.map((item, index) => (
              <li key={`${item.kind}-${item.decision_id ?? item.entity_id ?? ""}-${index}`} className="flex flex-col gap-1 py-2 first:pt-0 last:pb-0">
                <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
                  <span className="font-mono tabular-nums text-text-secondary">{feedTime(item.at)}</span>
                  <span className="text-text-secondary">{item.kind === "decision" ? t("feed.decision") : t("feed.journal")}</span>
                  <span className="font-medium text-text-primary">{item.title}</span>
                  <span className="text-text-secondary">{t("feed.who", { actor: actorText(item.actor) })}</span>
                </div>
                <Outcome item={item} onDone={feed.reload} />
              </li>
            ))}
          </ul>
        )}
      </Block>
    </section>
  );
}
