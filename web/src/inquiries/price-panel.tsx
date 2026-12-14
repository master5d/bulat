import { Button } from "@desops/ui-kit/components/button";
import { Link } from "react-router";

import { BlockFrame } from "../components/block";
import { StatusBadge } from "../components/status-badge";
import { t } from "../i18n/t";
import { InquiryStatusBadge, OriginBadge, ProvenanceBar } from "./badges";
import { actorLogin, factor, fork } from "./format";
import type { InquiryBlockProps } from "./inquiry-card";
import { otherLineLabel, quoteLineValue } from "./positions-block";
import type { InquiryCard } from "./types";

const NUMERIC = "font-mono tabular-nums";
const reviewTime = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "UTC", year: "numeric", month: "long", day: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short",
});

function ReviewEvent({ actor, at }: { actor: string | null; at: string | null }) {
  return (
    <div className="flex flex-wrap gap-x-2">
      {actor && <span className="break-all">{actorLogin(actor) ?? actor}</span>}
      {at && <time dateTime={at} className={NUMERIC}>{reviewTime.format(new Date(at))}</time>}
    </div>
  );
}

function ReviewSummary({ card }: { card: InquiryCard }) {
  const { inquiry, references_changed } = card;
  const review = card.review ?? inquiry;
  const hasSubmission = review.submitted_by != null || review.submitted_at != null;
  const hasConfirmation = review.confirmed_by != null || review.confirmed_at != null;
  return (
    <section className="space-y-2 border-t border-surface-variant pt-3">
      <h3 className="text-sm font-semibold">{t("inquiry.card.review.title")}</h3>
      <dl className="space-y-2 text-dense">
        {hasSubmission && <div>
          <dt className="text-text-secondary">{t("inquiry.card.review.submitted")}</dt>
          <dd><ReviewEvent actor={review.submitted_by} at={review.submitted_at} /></dd>
        </div>}
        {review.review_note && <div>
          <dt className="text-text-secondary">{t("inquiry.card.review.note")}</dt>
          <dd className="whitespace-pre-wrap break-words">{review.review_note}</dd>
        </div>}
        {hasConfirmation && <div>
          <dt className="text-text-secondary">{t("inquiry.card.review.confirmed")}</dt>
          <dd><ReviewEvent actor={review.confirmed_by} at={review.confirmed_at} /></dd>
        </div>}
        {inquiry.outcome != null && <div>
          <dt className="text-text-secondary">{t("inquiry.card.review.outcome")}</dt>
          <dd className="space-y-1">
            <InquiryStatusBadge row={{ ...inquiry, outcome: inquiry.outcome }} />
            {inquiry.outcome_reason && <p className="whitespace-pre-wrap break-words">{inquiry.outcome_reason}</p>}
            {inquiry.outcome === "order" && inquiry.order_id != null && <p>
              <Link className="text-primary underline underline-offset-2" to={`/orders/${inquiry.order_id}`}>
                {t("inquiry.card.review.order_link")}
              </Link>
            </p>}
          </dd>
        </div>}
      </dl>
      {!hasSubmission && !hasConfirmation && !review.review_note && inquiry.outcome == null && (
        <p className="text-dense text-text-secondary">{t("inquiry.card.review.empty")}</p>
      )}
      {references_changed && <div className="space-y-1">
        <StatusBadge tone="warning" label={t("inquiry.card.review.references_changed")} />
        <p className="text-dense text-text-secondary">{t("inquiry.card.review.snapshot_price")}</p>
      </div>}
    </section>
  );
}

function amount(min: string | null | undefined, max = min): string {
  return min == null || max == null ? t("materials.no_value") : fork(min, max);
}

export function PricePanel({ card, canEdit, onEditFactors }: InquiryBlockProps & { onEditFactors?: () => void }) {
  const { inquiry, quote } = card;
  const incomplete = quote?.complete === false;
  const missingWork = quote?.positions?.some((position) => position.lines?.some((line) => line.missing != null))
    || quote?.work?.some((line) => line.missing != null);
  const missingMetal = quote?.metal?.some((line) => line.missing != null);
  const manualMetal = quote?.metal?.find((line) => line.label === "metal_manual");
  const noValue = t("materials.no_value");
  const total = amount(quote?.total_min, quote?.total_max);
  const provenance = quote?.provenance_max;
  const other = quote?.other ?? [];
  const isRange = quote?.total_min != null && quote?.total_max != null && total !== fork(quote.total_min, quote.total_min);
  return (
    <BlockFrame title={t("inquiry.card.price.title")}>
      <div className="space-y-3">
        {incomplete ? <StatusBadge tone="warning" label={t("inquiry.list.incomplete")} /> : <p className="flex flex-wrap items-baseline gap-x-2">
          <strong className={`text-lg leading-snug ${NUMERIC}`}>{total}</strong>
          <span className="text-dense text-text-secondary">{t("inquiry.card.price.net")}</span>
        </p>}
        <dl className="flex flex-wrap gap-x-4 gap-y-2 text-dense">
          <div>
            <dt className="text-text-secondary">{t("inquiry.card.price.load_factor")}</dt>
            <dd className={NUMERIC}>{inquiry.load_factor == null ? t("materials.no_value") : factor(inquiry.load_factor)}</dd>
          </div>
          <div>
            <dt className="text-text-secondary">{t("inquiry.card.price.urgency_factor")}</dt>
            <dd className={NUMERIC}>{inquiry.urgency_factor == null ? t("materials.no_value") : factor(inquiry.urgency_factor)}</dd>
          </div>
        </dl>
        {canEdit && onEditFactors && (
          <Button type="button" size="sm" variant="ghost" onClick={onEditFactors}>{t("order.edit")}</Button>
        )}
        <dl className="grid grid-cols-2 gap-x-3 gap-y-2 border-t border-surface-variant pt-3 text-dense">
          <dt className="text-text-secondary">{t("inquiry.card.price.work_base")}</dt>
          <dd className={`text-right ${NUMERIC}`}>{missingWork ? noValue : amount(quote?.work_base_min, quote?.work_base_max)}</dd>
          <dt className="text-text-secondary">{t("inquiry.card.price.work_factored")}</dt>
          <dd className={`text-right ${NUMERIC}`}>{missingWork ? noValue : amount(quote?.work_min, quote?.work_max)}</dd>
          <dt className="text-text-secondary">{t("inquiry.card.metal.title")}</dt>
          <dd className={`text-right ${NUMERIC}`}>{missingMetal ? noValue : amount(quote?.metal_total)}</dd>
          {manualMetal !== undefined && <>
            <dt className="text-text-secondary">
              {t("inquiry.line.metal_manual")}
              <div><OriginBadge origin={manualMetal.origin} /></div>
            </dt>
            <dd className={`text-right ${manualMetal.missing == null ? NUMERIC : ""}`}>{quoteLineValue(manualMetal)}</dd>
          </>}
          <dt className="text-text-secondary">{t("inquiry.card.price.other")}</dt>
          <dd className="text-right">
            {other.length > 0 ? <ul className="space-y-1">
              {other.map((line, index) => <li key={index} className="break-words">
                <span className={line.missing == null ? NUMERIC : undefined}>{quoteLineValue(line)}</span>
                {other.length > 1 && <span className="block text-text-secondary">{otherLineLabel(card.other_lines?.[index])}</span>}
              </li>)}
            </ul> : <span className={NUMERIC}>{quote?.other == null ? t("materials.no_value") : fork("0", "0")}</span>}
          </dd>
          <dt className="border-t border-surface-variant pt-2 font-semibold">{t("inquiry.list.price_net")}</dt>
          <dd className={`border-t border-surface-variant pt-2 text-right font-semibold ${NUMERIC}`}>{incomplete ? noValue : total}</dd>
        </dl>
        {!incomplete && provenance != null && <section className="space-y-2 border-t border-surface-variant pt-3">
          <h3 className="text-sm font-semibold">{t(isRange ? "inquiry.card.price.provenance_max" : "inquiry.card.price.provenance")}</h3>
          <ProvenanceBar parts={{
            reference: provenance.reference ?? "0", program: provenance.program ?? "0",
            expert: provenance.expert ?? "0", manual: provenance.manual ?? "0",
          }} />
        </section>}
        <ReviewSummary card={card} />
      </div>
    </BlockFrame>
  );
}
