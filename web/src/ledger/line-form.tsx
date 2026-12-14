import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { apiFetch, errorText } from "../api/client";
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
import { Select } from "../components/select";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import {
  type LedgerLine,
  type MaterialSource,
  type MaterialUnit,
  parseQtyThousandths,
} from "./types";

export type LineDraft = {
  materialName: string;
  unit: MaterialUnit;
  source: MaterialSource;
  need: string;
  note: string;
};

export type LineFormProps = {
  orderId: string;
  line: LedgerLine | null;
  defaultSource: MaterialSource;
  onSaved: () => void;
  onCancel: () => void;
  busy?: boolean;
  onSubmitStart?: () => boolean;
  onSubmitEnd?: () => void;
  draft?: LineDraft;
  onDraftChange?: (updater: (prev: LineDraft) => LineDraft) => void;
};

const SHOWN_FIELDS = new Set(["material_name", "unit", "source", "need", "note"]);

function initialNeed(line: LedgerLine | null): string {
  if (line === null) return "";
  const [whole = "0", frac = ""] = line.need.split(".");
  const trimmed = frac.replace(/0+$/, "");
  return trimmed.length > 0 ? `${whole}.${trimmed}` : whole;
}

export function createLineDraft(line: LedgerLine | null, defaultSource: MaterialSource): LineDraft {
  return {
    materialName: line?.material_name ?? "",
    unit: line?.unit ?? "kg",
    source: line?.source ?? defaultSource,
    need: initialNeed(line),
    note: line?.note ?? "",
  };
}

export function LineForm({
  orderId,
  line,
  defaultSource,
  onSaved,
  onCancel,
  busy = false,
  onSubmitStart,
  onSubmitEnd,
  draft,
  onDraftChange,
}: LineFormProps) {
  const isEdit = line !== null;
  const unitLocked = isEdit && line.movements.length > 0;
  const formRef = useRef<HTMLFormElement>(null);
  const submittingRef = useRef(false);
  const onDraftChangeRef = useRef(onDraftChange);
  onDraftChangeRef.current = onDraftChange;

  const [trackedLine, setTrackedLine] = useState<{
    id: string;
    unit: MaterialUnit;
    unitLocked: boolean;
  } | null>(() => (line ? { id: line.id, unit: line.unit, unitLocked: line.movements.length > 0 } : null));
  const [localDraft, setLocalDraft] = useState<LineDraft>(() => createLineDraft(line, defaultSource));

  if (
    line !== null &&
    (trackedLine === null ||
      trackedLine.id !== line.id ||
      trackedLine.unit !== line.unit ||
      (!trackedLine.unitLocked && unitLocked && localDraft.unit !== line.unit))
  ) {
    setTrackedLine({ id: line.id, unit: line.unit, unitLocked });
    setLocalDraft(createLineDraft(line, defaultSource));
  } else if (line === null && trackedLine !== null) {
    setTrackedLine(null);
    setLocalDraft(createLineDraft(null, defaultSource));
  } else if (line !== null && trackedLine !== null && trackedLine.unitLocked !== unitLocked) {
    setTrackedLine({ id: line.id, unit: line.unit, unitLocked });
  }

  const prevLineRef = useRef<{ id: string; unit: MaterialUnit; unitLocked: boolean } | null>(
    line ? { id: line.id, unit: line.unit, unitLocked: line.movements.length > 0 } : null,
  );
  const currentDraft = draft ?? localDraft;
  const currentUnitForEffect = currentDraft.unit;

  useEffect(() => {
    const prev = prevLineRef.current;
    const next = line ? { id: line.id, unit: line.unit, unitLocked } : null;
    prevLineRef.current = next;
    if (line === null || prev === null) return;
    const unitChanged = prev.id !== line.id || prev.unit !== line.unit;
    const newlyLockedWithMismatch = !prev.unitLocked && unitLocked && currentUnitForEffect !== line.unit;
    if (!unitChanged && !newlyLockedWithMismatch) return;
    if (onDraftChangeRef.current) {
      onDraftChangeRef.current(() => createLineDraft(line, defaultSource));
    }
  }, [line, unitLocked, defaultSource, currentUnitForEffect]);

  const [localSubmitting, setLocalSubmitting] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  const submitting = localSubmitting || busy;

  function updateDraft(patch: Partial<LineDraft>) {
    if (onDraftChange) {
      onDraftChange((prev) => ({ ...prev, ...patch }));
    } else {
      setLocalDraft((prev) => ({ ...prev, ...patch }));
    }
  }

  useFocusFirstInvalid(formRef, failure);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (submittingRef.current || busy) return;

    const fields: Record<string, string> = {};
    const cleanName = currentDraft.materialName.trim();
    if (cleanName.length === 0) {
      fields.material_name = t("ledger.line_form.name_required");
    }
    const normalizedNeed = decimalText(currentDraft.need);
    if (parseQtyThousandths(normalizedNeed, { allowZero: true }) === null) {
      fields.need = t("ledger.line_form.need_invalid");
    }
    if (Object.keys(fields).length > 0) {
      setFailure({ fields, form: null });
      return;
    }

    if (onSubmitStart && !onSubmitStart()) return;
    submittingRef.current = true;
    setLocalSubmitting(true);
    setFailure(NO_FAILURE);
    const cleanNote = currentDraft.note.trim() || null;

    try {
      if (line !== null) {
        const body: Record<string, unknown> = {
          material_name: cleanName,
          source: currentDraft.source,
          need: normalizedNeed,
          note: cleanNote,
        };
        if (!unitLocked && currentDraft.unit !== line.unit) {
          body.unit = currentDraft.unit;
        }
        await apiFetch(`/material-lines/${line.id}`, { method: "PATCH", json: body });
      } else {
        await apiFetch(`/orders/${orderId}/material-lines`, {
          method: "POST",
          json: {
            material_name: cleanName,
            unit: currentDraft.unit,
            source: currentDraft.source,
            need: normalizedNeed,
            note: cleanNote,
          },
        });
      }
      onSaved();
    } catch (caught) {
      const apiErr = asApiError(caught);
      if (apiErr.code === "material_qty_invalid") {
        setFailure({ fields: { need: errorText(apiErr) }, form: null });
      } else if (apiErr.code === "material_unit_locked") {
        setFailure({ fields: { unit: errorText(apiErr) }, form: null });
      } else {
        setFailure(failureOf(caught, (path) => SHOWN_FIELDS.has(path)));
      }
    } finally {
      submittingRef.current = false;
      setLocalSubmitting(false);
      onSubmitEnd?.();
    }
  }

  const prefix = isEdit ? `ledger-line-edit-${line.id}` : "ledger-line-add";

  return (
    <form ref={formRef} onSubmit={(e) => void handleSubmit(e)} noValidate className="flex flex-col gap-3">
      <h3 className="text-sm font-semibold text-text-primary">
        {isEdit ? t("ledger.line_form.edit_title") : t("ledger.line_form.add_title")}
      </h3>
      {failure.form !== null && <ErrorLine error={failure.form} />}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <FormField id={`${prefix}-name`} label={t("ledger.line_form.material_name")} error={failure.fields.material_name}>
          {(aria) => (
            <TextInput
              {...aria}
              value={currentDraft.materialName}
              onChange={(e) => updateDraft({ materialName: e.target.value })}
              disabled={submitting}
              maxLength={255}
            />
          )}
        </FormField>

        <FormField
          id={`${prefix}-need`}
          label={t("ledger.line_form.need")}
          hint={t("ledger.line_form.need_hint")}
          error={failure.fields.need}
        >
          {(aria) => (
            <TextInput
              {...aria}
              inputMode="decimal"
              value={currentDraft.need}
              onChange={(e) => updateDraft({ need: e.target.value })}
              disabled={submitting}
            />
          )}
        </FormField>

        <FormField
          id={`${prefix}-unit`}
          label={t("ledger.line_form.unit")}
          hint={unitLocked ? t("ledger.line_form.unit_locked_hint") : undefined}
          error={failure.fields.unit}
        >
          {(aria) => (
            <Select
              {...aria}
              value={currentDraft.unit}
              onChange={(e) => updateDraft({ unit: e.target.value as MaterialUnit })}
              disabled={submitting || unitLocked}
            >
              <option value="kg">{t("ledger.unit.kg")}</option>
              <option value="m">{t("ledger.unit.m")}</option>
            </Select>
          )}
        </FormField>

        <FormField id={`${prefix}-source`} label={t("ledger.line_form.source")} error={failure.fields.source}>
          {(aria) => (
            <Select
              {...aria}
              value={currentDraft.source}
              onChange={(e) => updateDraft({ source: e.target.value as MaterialSource })}
              disabled={submitting}
            >
              <option value="stock">{t("ledger.source.stock")}</option>
              <option value="client">{t("ledger.source.client")}</option>
            </Select>
          )}
        </FormField>
      </div>

      <FormField id={`${prefix}-note`} label={t("ledger.line_form.note")} error={failure.fields.note}>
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
          {t("ledger.line_form.cancel")}
        </Button>
        <Button type="submit" size="sm" disabled={submitting}>
          {submitting
            ? t("common.sending")
            : isEdit
              ? t("ledger.line_form.submit_edit")
              : t("ledger.line_form.submit_add")}
        </Button>
      </div>
    </form>
  );
}
