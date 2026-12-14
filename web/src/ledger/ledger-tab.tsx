import { Button } from "@desops/ui-kit/components/button";
import { Card } from "@desops/ui-kit/components/card";
import { useEffect, useRef, useState } from "react";

import { type ApiError, apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { useAuth } from "../auth/auth-context";
import { isOffice } from "../auth/roles";
import { Block, type BlockState, ErrorLine } from "../components/block";
import { ConfirmDialog } from "../components/confirm-dialog";
import { asApiError } from "../components/field-error";
import { StatusBadge } from "../components/status-badge";
import { t } from "../i18n/t";
import { formatDateWithYear } from "../lib/format";
import type { Order } from "../orders/order-card";
import { createLineDraft, type LineDraft, LineForm } from "./line-form";
import { emptyMovementDraft, type MovementDraft, MovementForm } from "./movement-form";
import {
  formatLedgerQty,
  isPositiveQty,
  type LedgerLine,
  type LedgerReply,
  type MaterialSource,
  type MaterialUnit,
  type MovementKind,
} from "./types";

type ActivePanel =
  | { kind: "none" }
  | { kind: "add"; draft: LineDraft }
  | { kind: "edit"; lineId: string; baseUnit: MaterialUnit; draft: LineDraft }
  | { kind: "movement"; lineId: string; movementKind: MovementKind; unit: MaterialUnit; draft: MovementDraft };

const EMPTY_MOVEMENT_DRAFT: MovementDraft = emptyMovementDraft();

function QtyMetric({ label, value, unit }: { label: string; value: string; unit: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <dt className="text-dense text-text-secondary">{label}</dt>
      <dd className="font-mono text-dense tabular-nums text-text-primary">
        {formatLedgerQty(value)} {unit}
      </dd>
    </div>
  );
}

export function LedgerTab({ orderId }: { orderId: string }) {
  const order = useApi<Order>(`/orders/${orderId}`);
  const ledger = useApi<LedgerReply>(`/orders/${orderId}/material`);
  const role = useAuth().me?.role;
  const office = isOffice(role);

  const [panel, setPanel] = useState<ActivePanel>({ kind: "none" });
  const [saving, setSaving] = useState(false);
  const savingRef = useRef(false);
  const [removingLine, setRemovingLine] = useState<LedgerLine | null>(null);
  const [removeError, setRemoveError] = useState<ApiError | null>(null);

  const isClosed = order.data !== null && order.data.status === "closed";
  // Fail-closed: write actions appear only for office on an open loaded order; return stays for closed orders too.
  const canWrite = office && order.data !== null && !isClosed;
  const canReturn = office && order.data !== null;
  const defaultSource: MaterialSource = order.data?.inquiry_metal_mode === "customer" ? "client" : "stock";

  useEffect(() => {
    if (ledger.data === null) return;
    setPanel((current) => {
      if (current.kind !== "movement" && current.kind !== "edit") return current;
      const line = ledger.data?.lines.find((item) => item.id === current.lineId);
      if (!line) return current;
      if (current.kind === "movement") {
        if (line.unit === current.unit) return current;
        return { ...current, unit: line.unit, draft: emptyMovementDraft() };
      }
      const unitLockedConflict = line.movements.length > 0 && current.draft.unit !== line.unit;
      if (line.unit === current.baseUnit && !unitLockedConflict) return current;
      return { ...current, baseUnit: line.unit, draft: createLineDraft(line, line.source) };
    });
  }, [ledger.data]);

  const blockState: BlockState<LedgerReply> = {
    loading: (ledger.loading || order.loading) && ledger.data === null,
    error: ledger.error,
    data: ledger.data,
    reload: () => {
      ledger.reload();
      if (order.error !== null) order.reload();
    },
  };

  function beginWrite(): boolean {
    if (savingRef.current) return false;
    savingRef.current = true;
    setSaving(true);
    return true;
  }

  function endWrite() {
    if (!savingRef.current) return;
    savingRef.current = false;
    setSaving(false);
  }

  function closePanel() {
    if (savingRef.current) return;
    setPanel({ kind: "none" });
  }

  function openAdd() {
    if (savingRef.current) return;
    setPanel((current) =>
      current.kind === "add" ? current : { kind: "add", draft: createLineDraft(null, defaultSource) },
    );
  }

  function openEdit(line: LedgerLine) {
    if (savingRef.current) return;
    setPanel((current) =>
      current.kind === "edit" && current.lineId === line.id && current.baseUnit === line.unit
        ? current
        : { kind: "edit", lineId: line.id, baseUnit: line.unit, draft: createLineDraft(line, defaultSource) },
    );
  }

  function openMovement(line: LedgerLine, movementKind: MovementKind) {
    if (savingRef.current) return;
    setPanel((current) => {
      if (
        current.kind === "movement" &&
        current.lineId === line.id &&
        current.movementKind === movementKind &&
        current.unit === line.unit
      ) {
        return current;
      }
      return {
        kind: "movement",
        lineId: line.id,
        movementKind,
        unit: line.unit,
        draft: emptyMovementDraft(),
      };
    });
  }

  function openRemove(line: LedgerLine) {
    if (savingRef.current) return;
    setRemoveError(null);
    setRemovingLine(line);
  }

  function updateAddDraft(updater: (prev: LineDraft) => LineDraft) {
    setPanel((current) => (current.kind === "add" ? { ...current, draft: updater(current.draft) } : current));
  }

  function updateEditDraft(lineId: string, baseUnit: MaterialUnit, updater: (prev: LineDraft) => LineDraft) {
    setPanel((current) =>
      current.kind === "edit" && current.lineId === lineId && current.baseUnit === baseUnit
        ? { ...current, draft: updater(current.draft) }
        : current,
    );
  }

  function updateMovementDraft(
    lineId: string,
    movementKind: MovementKind,
    unit: MaterialUnit,
    updater: (prev: MovementDraft) => MovementDraft,
  ) {
    setPanel((current) =>
      current.kind === "movement" &&
      current.lineId === lineId &&
      current.movementKind === movementKind &&
      current.unit === unit
        ? { ...current, draft: updater(current.draft) }
        : current,
    );
  }

  function handleAddSaved() {
    setPanel((current) => (current.kind === "add" ? { kind: "none" } : current));
    ledger.reload();
  }

  function handleEditSaved(lineId: string) {
    setPanel((current) => (current.kind === "edit" && current.lineId === lineId ? { kind: "none" } : current));
    ledger.reload();
  }

  function handleMovementSaved(lineId: string, kind: MovementKind) {
    setPanel((current) =>
      current.kind === "movement" && current.lineId === lineId && current.movementKind === kind
        ? { kind: "none" }
        : current,
    );
    ledger.reload();
  }

  async function confirmRemove(line: LedgerLine) {
    if (!beginWrite()) return;
    setRemoveError(null);
    try {
      await apiFetch(`/material-lines/${line.id}`, { method: "DELETE" });
      setRemovingLine(null);
      setPanel((current) =>
        (current.kind === "edit" || current.kind === "movement") && current.lineId === line.id
          ? { kind: "none" }
          : current,
      );
      ledger.reload();
    } catch (caught) {
      setRemoveError(asApiError(caught));
    } finally {
      endWrite();
    }
  }

  return (
    <section aria-label={t("ledger.title")} className="min-w-0">
      <Block title={t("ledger.title")} state={blockState} empty={() => false} emptyText={t("ledger.empty")}>
        {(data) => (
          <div className="flex min-w-0 flex-col gap-4">
            {order.error !== null && <ErrorLine error={order.error} onRetry={order.reload} />}
            {(canWrite || (office && isClosed)) && (
              <div className="flex flex-wrap items-center gap-3">
                {office && isClosed && (
                  <p className="text-dense text-text-secondary">{t("ledger.closed_note")}</p>
                )}
                {canWrite && (
                  <div className="ml-auto">
                    <Button
                      type="button"
                      size="sm"
                      onClick={openAdd}
                      disabled={saving || panel.kind === "add"}
                    >
                      {t("ledger.add_line")}
                    </Button>
                  </div>
                )}
              </div>
            )}

            {panel.kind === "add" && canWrite && (
              <Card className="p-3">
                <LineForm
                  orderId={orderId}
                  line={null}
                  defaultSource={defaultSource}
                  busy={saving}
                  onSubmitStart={beginWrite}
                  onSubmitEnd={endWrite}
                  draft={panel.draft}
                  onDraftChange={updateAddDraft}
                  onSaved={handleAddSaved}
                  onCancel={closePanel}
                />
              </Card>
            )}

            {data.lines.length === 0 ? (
              <p className="text-sm text-text-secondary">{t("ledger.empty")}</p>
            ) : (
              <div className="flex min-w-0 flex-col gap-3">
                {data.lines.map((line) => {
                  const unitLabel = t(`ledger.unit.${line.unit}`);
                  const hasMissing = isPositiveQty(line.missing);
                  const isEditing = panel.kind === "edit" && panel.lineId === line.id;
                  const editDraft =
                    panel.kind === "edit" &&
                    panel.lineId === line.id &&
                    panel.baseUnit === line.unit &&
                    !(line.movements.length > 0 && panel.draft.unit !== line.unit)
                      ? panel.draft
                      : createLineDraft(line, defaultSource);
                  const activeMovement =
                    panel.kind === "movement" && panel.lineId === line.id ? panel.movementKind : null;
                  const movementDraft =
                    panel.kind === "movement" &&
                    panel.lineId === line.id &&
                    panel.movementKind === activeMovement &&
                    panel.unit === line.unit
                      ? panel.draft
                      : EMPTY_MOVEMENT_DRAFT;

                  return (
                    <article
                      key={line.id}
                      className="min-w-0 rounded-md border border-surface-variant bg-surface p-3"
                    >
                      <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
                        <div className="flex min-w-0 flex-wrap items-center gap-2">
                          <h3 className="min-w-0 break-words [overflow-wrap:anywhere] text-sm font-semibold text-text-primary">
                            {line.material_name}
                          </h3>
                          <StatusBadge
                            tone={line.source === "client" ? "neutral" : "good"}
                            label={t(`ledger.source.${line.source}`)}
                          />
                          {hasMissing && (
                            <StatusBadge
                              tone="warning"
                              label={t("ledger.missing_hint", {
                                qty: formatLedgerQty(line.missing),
                                unit: unitLabel,
                              })}
                            />
                          )}
                        </div>

                        {(canWrite || canReturn) && (
                          <div className="flex flex-wrap items-center gap-1.5">
                            {canWrite && (
                              <>
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="outline"
                                  disabled={saving}
                                  onClick={() => openMovement(line, "issue")}
                                >
                                  {t("ledger.action.issue")}
                                </Button>
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="outline"
                                  disabled={saving}
                                  onClick={() => openMovement(line, "use")}
                                >
                                  {t("ledger.action.use")}
                                </Button>
                              </>
                            )}
                            {canReturn && (
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                disabled={saving}
                                onClick={() => openMovement(line, "return")}
                              >
                                {t("ledger.action.return")}
                              </Button>
                            )}
                            {canWrite && (
                              <>
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="ghost"
                                  disabled={saving}
                                  onClick={() => openEdit(line)}
                                >
                                  {t("ledger.action.edit")}
                                </Button>
                                {line.movements.length === 0 && (
                                  <Button
                                    type="button"
                                    size="sm"
                                    variant="ghost"
                                    disabled={saving}
                                    onClick={() => openRemove(line)}
                                  >
                                    {t("ledger.action.remove")}
                                  </Button>
                                )}
                              </>
                            )}
                          </div>
                        )}
                      </div>

                      {line.note !== null && (
                        <p className="mt-1 min-w-0 break-words [overflow-wrap:anywhere] text-dense text-text-secondary">
                          {line.note}
                        </p>
                      )}

                      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-3 md:grid-cols-6">
                        <QtyMetric label={t("ledger.col.need")} value={line.need} unit={unitLabel} />
                        <QtyMetric label={t("ledger.col.issued")} value={line.issued} unit={unitLabel} />
                        <QtyMetric label={t("ledger.col.used")} value={line.used} unit={unitLabel} />
                        <QtyMetric label={t("ledger.col.returned")} value={line.returned} unit={unitLabel} />
                        <QtyMetric label={t("ledger.col.on_hand")} value={line.on_hand} unit={unitLabel} />
                        <QtyMetric label={t("ledger.col.missing")} value={line.missing} unit={unitLabel} />
                      </dl>

                      {isEditing && canWrite && panel.kind === "edit" && (
                        <div className="mt-3 border-t border-surface-variant pt-3">
                          <LineForm
                            key={`${line.id}:${line.unit}`}
                            orderId={orderId}
                            line={line}
                            defaultSource={defaultSource}
                            busy={saving}
                            onSubmitStart={beginWrite}
                            onSubmitEnd={endWrite}
                            draft={editDraft}
                            onDraftChange={(updater) => updateEditDraft(line.id, line.unit, updater)}
                            onSaved={() => handleEditSaved(line.id)}
                            onCancel={closePanel}
                          />
                        </div>
                      )}

                      {activeMovement !== null && (canWrite || (canReturn && activeMovement === "return")) && (
                        <div className="mt-3 border-t border-surface-variant pt-3">
                          <MovementForm
                            key={`${line.id}:${activeMovement}:${line.unit}`}
                            line={line}
                            kind={activeMovement}
                            busy={saving}
                            onSubmitStart={beginWrite}
                            onSubmitEnd={endWrite}
                            draft={movementDraft}
                            onDraftChange={(updater) => updateMovementDraft(line.id, activeMovement, line.unit, updater)}
                            onSaved={() => handleMovementSaved(line.id, activeMovement)}
                            onCancel={closePanel}
                          />
                        </div>
                      )}

                      <div className="mt-3 border-t border-surface-variant pt-2">
                        <h4 className="mb-1 text-dense font-medium text-text-secondary">
                          {t("ledger.movements.title")}
                        </h4>
                        {line.movements.length === 0 ? (
                          <p className="text-dense text-text-secondary">{t("ledger.movements.empty")}</p>
                        ) : (
                          <ul className="flex min-w-0 flex-col gap-1">
                            {line.movements.map((mov) => (
                              <li
                                key={mov.id}
                                className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-0.5 text-dense text-text-primary"
                              >
                                <span className="text-text-secondary">{formatDateWithYear(mov.moved_on)}</span>
                                <span>{t(`ledger.movement.${mov.kind}`)}</span>
                                <span className="font-mono tabular-nums">
                                  {formatLedgerQty(mov.qty)} {unitLabel}
                                </span>
                                {mov.note !== null && (
                                  <span className="min-w-0 break-words [overflow-wrap:anywhere] text-text-secondary">
                                    {mov.note}
                                  </span>
                                )}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </Block>

      {removingLine !== null && (
        <ConfirmDialog
          open
          danger
          title={t("ledger.remove.title")}
          text={t("ledger.remove.text", { name: removingLine.material_name })}
          confirm={t("ledger.remove.confirm")}
          keep={t("ledger.remove.cancel")}
          sending={saving}
          error={removeError}
          onConfirm={() => void confirmRemove(removingLine)}
          onClose={() => {
            if (!savingRef.current) setRemovingLine(null);
          }}
        />
      )}
    </section>
  );
}
