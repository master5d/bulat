import { Button } from "@desops/ui-kit/components/button";
import { useRef, useState } from "react";
import { Link } from "react-router";

import { type ApiError, apiFetch, COMPUTE_TIMEOUT_MS } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, BlockFrame, type BlockState, ErrorLine } from "../components/block";
import { ConfirmDialog } from "../components/confirm-dialog";
import { asApiError } from "../components/field-error";
import { StatusBadge, type StatusTone } from "../components/status-badge";
import { Tabs } from "../components/tabs";
import { t } from "../i18n/t";
import type { Order } from "../orders/order-card";
import { rub, variantOf } from "./format";
import { SummaryTable } from "./summary-table";
import { PartsImport } from "./parts-import";
import type { CuttingState, VariantKey } from "./types";
import { VariantCards } from "./variant-cards";

function defaultVariant(state: CuttingState): VariantKey {
  if (state.applied !== null) return state.applied.variant;
  if (state.plan?.data.recommended !== null && state.plan?.data.recommended !== undefined) {
    return state.plan.data.recommended;
  }
  return "no_splice";
}

function planStatus(state: CuttingState): { tone: StatusTone; label: string } {
  if (state.plan === null) {
    return { tone: "neutral", label: t("materials.status.missing") };
  }
  if (state.plan.stale) {
    return { tone: "warning", label: t("materials.status.stale") };
  }
  return { tone: "good", label: t("materials.status.fresh") };
}

export function MaterialsTab({ orderId }: { orderId: string }) {
  const order = useApi<Order>(`/orders/${orderId}`);
  const cutting = useApi<CuttingState>(`/orders/${orderId}/cutting-plan`);
  const [computedState, setComputedState] = useState<CuttingState | null>(null);
  const [selectedVariant, setSelectedVariant] = useState<VariantKey | null>(null);
  const [importOpen, setImportOpen] = useState(false);

  const computingRef = useRef(false);
  const [computing, setComputing] = useState(false);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const [retryCompute, setRetryCompute] = useState(false);

  const applyingRef = useRef(false);
  const [applyingKey, setApplyingKey] = useState<VariantKey | null>(null);
  const [applyingBusy, setApplyingBusy] = useState(false);
  const [applyError, setApplyError] = useState<ApiError | null>(null);

  const effectiveData = computedState ?? cutting.data;
  // Fail-closed: until the order is read and known to be open, no changing action is offered.
  const isClosed = order.data === null || order.data.status === "closed";

  const blockState: BlockState<CuttingState> = {
    loading: (cutting.loading || order.loading) && effectiveData === null,
    error: cutting.error,
    data: effectiveData,
    reload: () => {
      setComputedState(null);
      cutting.reload();
      if (order.error !== null) order.reload();
    },
  };

  async function compute() {
    if (computingRef.current) return;
    computingRef.current = true;
    setComputing(true);
    setActionError(null);
    setRetryCompute(false);
    try {
      const next = await apiFetch<CuttingState>(`/orders/${orderId}/cutting-plan`, {
        method: "POST",
        timeoutMs: COMPUTE_TIMEOUT_MS,
      });
      if (next !== null && typeof next === "object" && "summary" in next) {
        setComputedState(next);
        setSelectedVariant(null);
      } else {
        setComputedState(null);
        setSelectedVariant(null);
        cutting.reload();
      }
    } catch (caught) {
      setActionError(asApiError(caught));
      setRetryCompute(true);
    } finally {
      computingRef.current = false;
      setComputing(false);
    }
  }

  function startApply(key: VariantKey) {
    setActionError(null);
    setRetryCompute(false);
    setApplyError(null);
    setApplyingKey(key);
  }

  function imported() {
    setComputedState(null);
    setSelectedVariant(null);
    cutting.reload();
  }

  async function confirmApply(variant: VariantKey, fingerprint: string) {
    if (applyingRef.current) return;
    applyingRef.current = true;
    setApplyingBusy(true);
    setApplyError(null);
    try {
      await apiFetch(`/orders/${orderId}/cutting-plan/apply`, {
        method: "POST",
        json: { variant, fingerprint },
      });
      setApplyingKey(null);
      setComputedState(null);
      setSelectedVariant(null);
      cutting.reload();
    } catch (caught) {
      const failure = asApiError(caught);
      if (failure.status === 409 || failure.code === "cutting_plan_stale") {
        setApplyingKey(null);
        setActionError(failure);
        setRetryCompute(false);
        setComputedState(null);
        cutting.reload();
      } else {
        setApplyError(failure);
      }
    } finally {
      applyingRef.current = false;
      setApplyingBusy(false);
    }
  }

  const applyingVariant =
    applyingKey !== null && effectiveData?.plan !== null && effectiveData?.plan !== undefined
      ? variantOf(effectiveData.plan.data, applyingKey)
      : null;

  return (
    <section aria-label={t("materials.title")} className="min-w-0">
      <Block title={t("materials.title")} state={blockState} empty={() => false} emptyText={t("materials.empty")}>
        {(data) => {
          if (data.parts === 0) {
            return (
              <div className="flex flex-wrap items-center gap-3">
                <p className="text-sm text-text-secondary">{t("materials.empty")}</p>
                {!isClosed && (
                  <Button type="button" size="sm" onClick={() => setImportOpen(true)}>
                    {t("materials.import.open")}
                  </Button>
                )}
              </div>
            );
          }

          const status = planStatus(data);
          const activeVariant = selectedVariant ?? defaultVariant(data);
          const blocked = data.plan?.stale ? t("materials.blocked.stale") : null;

          return (
            <div className="flex flex-col gap-4">
              <div className="flex flex-wrap items-center gap-3">
                <StatusBadge tone={status.tone} label={status.label} />
                {!isClosed && (
                  <div className="ml-auto flex flex-wrap items-center gap-2">
                    <Button type="button" size="sm" variant="outline" onClick={() => setImportOpen(true)}>
                      {t("materials.import.open")}
                    </Button>
                    <Button type="button" size="sm" variant="outline" disabled={computing} onClick={() => void compute()}>
                      {data.plan === null ? t("materials.compute") : t("materials.recompute")}
                    </Button>
                  </div>
                )}
              </div>

              {actionError !== null && (
                <ErrorLine error={actionError} onRetry={retryCompute ? () => void compute() : undefined} />
              )}

              {data.plan !== null && data.plan.stale && data.applied !== null && (
                <p className="text-sm text-text-secondary">
                  {t("materials.stale_applied", {
                    amount: rub(data.applied.amount) ?? data.applied.amount,
                  })}
                </p>
              )}

              {data.manual_materials && data.applied !== null && (
                <div>
                  <StatusBadge tone="warning" label={t("materials.manual_warning")} />
                </div>
              )}

              {data.proposed && (
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <StatusBadge tone="neutral" label={t("materials.proposed")} />
                  <Link to="/decisions" className="text-primary underline underline-offset-2">
                    {t("materials.proposed_link")}
                  </Link>
                </div>
              )}

              {data.plan !== null && (
                <VariantCards
                  state={data}
                  blocked={blocked}
                  onApply={isClosed ? null : (key) => startApply(key)}
                />
              )}

              <div className="flex flex-col gap-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-text-primary">{t("materials.summary_title")}</h3>
                  {data.plan !== null && (
                    <Tabs
                      label={t("materials.variant_tabs_label")}
                      items={[
                        { id: "no_splice", label: t("materials.variant.no_splice") },
                        { id: "splice", label: t("materials.variant.splice") },
                      ]}
                      value={activeVariant}
                      onChange={setSelectedVariant}
                    />
                  )}
                </div>
                <SummaryTable
                  data={data.plan === null ? null : data.plan.data}
                  summary={data.summary}
                  variant={activeVariant}
                />
              </div>
            </div>
          );
        }}
      </Block>
      {importOpen && <section aria-label={t("materials.import.title")} className="min-w-0">
        <BlockFrame title={t("materials.import.title")}>
          <PartsImport basePath={`/orders/${orderId}`} onImported={imported} />
        </BlockFrame>
      </section>}
      {applyingVariant !== null && effectiveData?.plan !== null && effectiveData?.plan !== undefined && (
        <ConfirmDialog
          open
          title={t("materials.apply.confirm_title", {
            variant: t(`materials.variant.${applyingVariant.key}`),
          })}
          text={t("materials.apply.confirm_text", {
            variant: t(`materials.variant.${applyingVariant.key}`),
            amount: rub(applyingVariant.cost) ?? "",
          })}
          confirm={t("materials.apply.confirm")}
          keep={t("materials.apply.cancel")}
          sending={applyingBusy}
          error={applyError}
          onConfirm={() => void confirmApply(applyingVariant.key, effectiveData.plan!.fingerprint)}
          onClose={() => setApplyingKey(null)}
        />
      )}
    </section>
  );
}
