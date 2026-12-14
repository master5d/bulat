import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { apiFetch, errorText } from "../api/client";
import { useShopDate } from "../app/shop-date";
import { ErrorLine } from "../components/block";
import {
  asApiError,
  decimalText,
  type Failure,
  failureOf,
  NO_FAILURE,
  useFocusFirstInvalid,
} from "../components/field-error";
import { FormField } from "../components/form-field";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { type LedgerLine, type MovementKind, parseQtyThousandths } from "./types";

export type MovementDraft = {
  qty: string;
  movedOn: string;
  dateTouched: boolean;
  note: string;
};

export function emptyMovementDraft(): MovementDraft {
  return { qty: "", movedOn: "", dateTouched: false, note: "" };
}

export type MovementFormProps = {
  line: LedgerLine;
  kind: MovementKind;
  onSaved: () => void;
  onCancel: () => void;
  busy?: boolean;
  onSubmitStart?: () => boolean;
  onSubmitEnd?: () => void;
  draft?: MovementDraft;
  onDraftChange?: (updater: (prev: MovementDraft) => MovementDraft) => void;
};

const SHOWN_FIELDS = new Set(["qty", "moved_on", "note"]);
const INLINE_QTY_CODES = new Set([
  "material_use_exceeds_on_hand",
  "material_return_exceeds_on_hand",
  "material_qty_invalid",
]);

export function MovementForm({
  line,
  kind,
  onSaved,
  onCancel,
  busy = false,
  onSubmitStart,
  onSubmitEnd,
  draft,
  onDraftChange,
}: MovementFormProps) {
  const { on: shopToday } = useShopDate();
  const formRef = useRef<HTMLFormElement>(null);
  const submittingRef = useRef(false);
  const onDraftChangeRef = useRef(onDraftChange);
  onDraftChangeRef.current = onDraftChange;

  const [localDraft, setLocalDraft] = useState<MovementDraft>(() => ({
    qty: "",
    movedOn: shopToday ?? "",
    dateTouched: false,
    note: "",
  }));
  const currentDraft = draft ?? localDraft;
  const [localSubmitting, setLocalSubmitting] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  const submitting = localSubmitting || busy;

  function updateDraft(patch: Partial<MovementDraft>) {
    if (onDraftChange) {
      onDraftChange((prev) => ({ ...prev, ...patch }));
    } else {
      setLocalDraft((prev) => ({ ...prev, ...patch }));
    }
  }

  useEffect(() => {
    if (shopToday !== null && !currentDraft.dateTouched && currentDraft.movedOn !== shopToday) {
      if (onDraftChangeRef.current) {
        onDraftChangeRef.current((prev) => (prev.dateTouched ? prev : { ...prev, movedOn: shopToday }));
      } else {
        setLocalDraft((prev) => (prev.dateTouched ? prev : { ...prev, movedOn: shopToday }));
      }
    }
  }, [shopToday, currentDraft.dateTouched, currentDraft.movedOn]);

  useFocusFirstInvalid(formRef, failure);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (submittingRef.current || busy) return;

    const fields: Record<string, string> = {};
    const normalizedQty = decimalText(currentDraft.qty);
    if (parseQtyThousandths(normalizedQty, { allowZero: false }) === null) {
      fields.qty = t("ledger.movement_form.qty_invalid");
    }
    if (currentDraft.movedOn.trim().length === 0) {
      fields.moved_on = t("ledger.movement_form.date_required");
    }
    if (Object.keys(fields).length > 0) {
      setFailure({ fields, form: null });
      return;
    }

    if (onSubmitStart && !onSubmitStart()) return;
    submittingRef.current = true;
    setLocalSubmitting(true);
    setFailure(NO_FAILURE);

    try {
      await apiFetch(`/material-lines/${line.id}/${kind}`, {
        method: "POST",
        json: {
          qty: normalizedQty,
          moved_on: currentDraft.movedOn,
          note: currentDraft.note.trim() || null,
        },
      });
      onSaved();
    } catch (caught) {
      const apiErr = asApiError(caught);
      if (INLINE_QTY_CODES.has(apiErr.code)) {
        setFailure({ fields: { qty: errorText(apiErr) }, form: null });
      } else {
        setFailure(failureOf(caught, (path) => SHOWN_FIELDS.has(path)));
      }
    } finally {
      submittingRef.current = false;
      setLocalSubmitting(false);
      onSubmitEnd?.();
    }
  }

  const prefix = `ledger-mov-${line.id}-${kind}`;
  const unitLabel = t(`ledger.unit.${line.unit}`);

  return (
    <form ref={formRef} onSubmit={(e) => void handleSubmit(e)} noValidate className="flex flex-col gap-3">
      <h4 className="text-sm font-semibold text-text-primary">
        {t(`ledger.movement_form.title.${kind}`)}
      </h4>
      {failure.form !== null && <ErrorLine error={failure.form} />}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <FormField
          id={`${prefix}-qty`}
          label={t("ledger.movement_form.qty", { unit: unitLabel })}
          hint={t("ledger.movement_form.qty_hint")}
          error={failure.fields.qty}
        >
          {(aria) => (
            <TextInput
              {...aria}
              inputMode="decimal"
              value={currentDraft.qty}
              onChange={(e) => updateDraft({ qty: e.target.value })}
              disabled={submitting}
            />
          )}
        </FormField>

        <FormField
          id={`${prefix}-date`}
          label={t("ledger.movement_form.moved_on")}
          error={failure.fields.moved_on}
        >
          {(aria) => (
            <TextInput
              {...aria}
              type="date"
              value={currentDraft.movedOn}
              onChange={(e) => updateDraft({ dateTouched: true, movedOn: e.target.value })}
              disabled={submitting}
            />
          )}
        </FormField>
      </div>

      <FormField id={`${prefix}-note`} label={t("ledger.movement_form.note")} error={failure.fields.note}>
        {(aria) => (
          <TextInput
            {...aria}
            value={currentDraft.note}
            onChange={(e) => updateDraft({ note: e.target.value })}
            disabled={submitting}
          />
        )}
      </FormField>

      <div className="flex flex-wrap justify-end gap-2">
        <Button type="button" size="sm" variant="ghost" disabled={submitting} onClick={onCancel}>
          {t("ledger.movement_form.cancel")}
        </Button>
        <Button type="submit" size="sm" disabled={submitting}>
          {submitting ? t("common.sending") : t(`ledger.movement_form.submit.${kind}`)}
        </Button>
      </div>
    </form>
  );
}
