import type { StatusTone } from "../components/status-badge";
import { t } from "../i18n/t";
import { formatPercent } from "../lib/format";
import { money } from "../orders/economics-block";

export const DEAL_STAGES = [
  "new",
  "calc",
  "approval",
  "prep",
  "work",
  "done",
  "closed",
  "declined",
] as const;

export type DealStage = (typeof DEAL_STAGES)[number];
export type DealKind = "inquiry" | "order";
export type DealsView = "board" | "list";

export type DealCard = {
  kind: DealKind;
  id: string;
  number: string;
  title: string;
  counterparty_name: string | null;
  amount: string | null;
  stage: DealStage;
  ready_by: string | null;
  responsible_name: string | null;
  responsible_user_id: string | null;
  order_type_name: string | null;
  order_type_id: string | null;
  paid_share: string | null;
};

export type DealsReply = {
  stages: DealStage[];
  deals: DealCard[];
};

export const STAGE_TONE: Record<DealStage, StatusTone> = {
  new: "neutral",
  calc: "neutral",
  approval: "warning",
  prep: "neutral",
  work: "good",
  done: "good",
  closed: "neutral",
  declined: "critical",
};

const RATIO_RE = /^(-)?(\d+)(?:\.(\d+))?$/;

export function dealHref(deal: Pick<DealCard, "kind" | "id">): string {
  return deal.kind === "order" ? `/orders/${deal.id}` : `/inquiries/${deal.id}`;
}

export function formatDealAmount(amount: string | null): string {
  if (amount === null) return t("deals.no_value");
  return t("deals.amount_net", { amount: money(amount) });
}

export function formatPaidShare(paidShare: string | null): string {
  if (paidShare === null) return t("deals.no_value");
  const match = RATIO_RE.exec(paidShare);
  if (match === null) return formatPercent(paidShare);
  const [, minus, whole, fraction = ""] = match;
  if (!minus) {
    const wholePart = BigInt(whole as string);
    const fracPart = BigInt(fraction.slice(0, 4).padEnd(4, "0"));
    if (wholePart > 1n || (wholePart === 1n && fracPart > 0n)) {
      return formatPercent("1.0000");
    }
  }
  return formatPercent(paidShare);
}
