import { StatusBadge, type StatusTone } from "../components/status-badge";
import { t } from "../i18n/t";
import type { Offer, OfferStatus } from "./offers-api";

const TONES: Record<OfferStatus, StatusTone> = {
  draft: "neutral", issued: "good", sent: "good", accepted: "good", declined: "critical", replaced: "neutral",
};

export function OfferStatusBadge({ offer }: { offer: Pick<Offer, "status" | "expired"> }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-1">
      <StatusBadge tone={TONES[offer.status]} label={t(`offer.status.${offer.status}`)} />
      {offer.expired && <StatusBadge tone="warning" label={t("offer.expired")} />}
    </span>
  );
}
