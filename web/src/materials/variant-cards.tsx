import { Button } from "@desops/ui-kit/components/button";

import { StatusBadge } from "../components/status-badge";
import { t } from "../i18n/t";
import { formatDate } from "../lib/format";
import { kg, percent, rub, variantOf } from "./format";
import type { CuttingState, VariantKey } from "./types";

const VARIANT_KEYS: VariantKey[] = ["no_splice", "splice"];

export function VariantCards({
  state,
  blocked,
  onApply,
}: {
  state: CuttingState;
  blocked: string | null;
  onApply?: ((variant: VariantKey) => void) | null;
}) {
  const { plan } = state;
  if (plan === null) return null;
  const { data } = plan;
  const commonBlocked = blocked ?? (plan.stale ? t("materials.blocked.stale") : null);

  return (
    <div className="flex flex-col gap-2">
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {VARIANT_KEYS.map((key) => {
          const variant = variantOf(data, key);
          const isRecommended = data.recommended === variant.key;
          const isAppliedCurrent =
            !plan.stale &&
            state.applied !== null &&
            state.applied.fingerprint === plan.fingerprint &&
            (state.fingerprint === null || state.applied.fingerprint === state.fingerprint) &&
            state.applied.variant === variant.key;

          let reason: string | null = commonBlocked;
          if (reason === null && variant.uncuttable.length > 0) {
            reason = t("materials.blocked.uncuttable", {
              positions: variant.uncuttable.join(t("materials.text_join")),
            });
          }
          if (reason === null && (!variant.cost_complete || variant.cost === null)) {
            reason = t("materials.blocked.cost_incomplete");
          }

          const hasCost = variant.cost_complete && variant.cost !== null;

          return (
            <section
              key={variant.key}
              aria-label={t(`materials.variant.${variant.key}`)}
              data-testid={`variant-${variant.key}`}
              className={`flex min-w-0 flex-col gap-3 rounded-md border p-3 ${
                isRecommended ? "border-primary" : "border-surface-variant"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-text-primary">{t(`materials.variant.${variant.key}`)}</h3>
                {isRecommended && (
                  <StatusBadge tone="good" label={t(`materials.recommended.${data.recommended_by}`)} />
                )}
              </div>
              <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 text-dense">
                <dt className="text-text-secondary">{t("materials.card.bars")}</dt>
                <dd className="text-right font-mono tabular-nums text-text-primary">{variant.bars}</dd>
                <dt className="text-text-secondary">{t("materials.card.purchased_kg")}</dt>
                <dd className="text-right font-mono tabular-nums text-text-primary">{kg(variant.purchased_kg)}</dd>
                <dt className="text-text-secondary">{t("materials.card.waste")}</dt>
                <dd className="text-right font-mono tabular-nums text-text-primary">
                  {t("materials.card.waste_value", {
                    kg: kg(variant.waste_kg),
                    pct: percent(variant.waste_pct),
                  })}
                </dd>
                <dt className="text-text-secondary">{t("materials.card.splices")}</dt>
                <dd className="text-right font-mono tabular-nums text-text-primary">{variant.splices}</dd>
                <dt className="text-text-secondary">{t("materials.card.cost")}</dt>
                <dd
                  className={`text-right ${
                    hasCost ? "font-mono font-semibold tabular-nums text-text-primary" : "text-text-secondary"
                  }`}
                >
                  {hasCost ? rub(variant.cost) : t("materials.cost_incomplete")}
                </dd>
              </dl>
              {isAppliedCurrent && state.applied !== null ? (
                <div className="mt-auto pt-1">
                  <StatusBadge
                    tone="good"
                    label={t("materials.applied_badge", {
                      amount: rub(state.applied.amount) ?? state.applied.amount,
                      date: formatDate(state.applied.at.slice(0, 10)),
                    })}
                  />
                </div>
              ) : (
                onApply !== null &&
                onApply !== undefined && (
                  <div className="mt-auto flex flex-col items-start gap-1 pt-1">
                    <Button
                      type="button"
                      size="sm"
                      variant={isRecommended ? "default" : "outline"}
                      disabled={reason !== null}
                      onClick={() => onApply(variant.key)}
                    >
                      {t("materials.apply")}
                    </Button>
                    {reason !== null && <p className="text-dense text-text-secondary">{reason}</p>}
                  </div>
                )
              )}
            </section>
          );
        })}
      </div>
      <p className="text-dense text-text-secondary">
        {t("materials.flat_estimate", {
          pct: data.flat.allowance_pct,
          cost:
            data.flat.cost_complete && data.flat.cost !== null
              ? (rub(data.flat.cost) ?? t("materials.cost_incomplete"))
              : t("materials.cost_incomplete"),
        })}
      </p>
    </div>
  );
}
