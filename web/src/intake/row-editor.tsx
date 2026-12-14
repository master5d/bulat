import { Button } from "@desops/ui-kit/components/button";
import { CircleAlert } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState } from "react";

import { FormField } from "../components/form-field";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { fieldLabel } from "./labels";
import { type ApplyOps, type ApplyResult, INTAKE_FIELDS, ELEMENT_FIELDS, type IntakeField, type IntakeOp, type IntakeRow } from "./types";

// An editor sends through the page's apply() and keeps the words of a refusal for itself: the person sees the error
// where they edited. A stale answer has no words here: the page shows its refresh block and the form stays as typed.
export function useApplied(apply: ApplyOps): {
  sending: boolean;
  error: string | null;
  run: (ops: IntakeOp[]) => Promise<ApplyResult>;
} {
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run(ops: IntakeOp[]): Promise<ApplyResult> {
    setSending(true);
    setError(null);
    const result = await apply(ops);
    if (!result.ok) setError(result.message);
    setSending(false);
    return result;
  }
  return { sending, error, run };
}

export function EditorError({ text }: { text: string | null }) {
  if (text === null) return null;
  return (
    <p role="alert" className="flex items-center gap-1 text-sm text-text-primary">
      <CircleAlert aria-hidden="true" className="size-4 shrink-0 text-status-critical" />
      <span>{text}</span>
    </p>
  );
}

export type Draft = Record<IntakeField, string>;
// snapshot: the values at the moment the form was opened. What the person changed is measured against these, never
// against a view that another window may have changed since.
export type RowDraft = { draft: Draft; snapshot: Draft };

function draftOf(row: IntakeRow): Draft {
  return Object.fromEntries([...new Set<IntakeField>([...INTAKE_FIELDS, ...ELEMENT_FIELDS])].map((field) => [field, row.fields?.[field] ?? ""])) as Draft;
}

// The open forms of a table, by row id. They live above the rows, so a row that moves keeps its form and its typing.
export function useRowEdits(): {
  drafts: ReadonlyMap<string, RowDraft>;
  open: (row: IntakeRow) => void;
  change: (id: string, field: IntakeField, value: string) => void;
  close: (id: string) => void;
  prune: (ids: readonly string[]) => void;
} {
  const [drafts, setDrafts] = useState<ReadonlyMap<string, RowDraft>>(() => new Map());
  const open = useCallback((row: IntakeRow) => {
    setDrafts((current) => {
      if (current.has(row.id)) return current;
      const next = new Map(current);
      next.set(row.id, { draft: draftOf(row), snapshot: draftOf(row) });
      return next;
    });
  }, []);
  const change = useCallback((id: string, field: IntakeField, value: string) => {
    setDrafts((current) => {
      const entry = current.get(id);
      if (entry === undefined) return current;
      const next = new Map(current);
      next.set(id, { ...entry, draft: { ...entry.draft, [field]: value } });
      return next;
    });
  }, []);
  const close = useCallback((id: string) => {
    setDrafts((current) => {
      if (!current.has(id)) return current;
      const next = new Map(current);
      next.delete(id);
      return next;
    });
  }, []);
  const prune = useCallback((ids: readonly string[]) => {
    setDrafts((current) => {
      const keep = new Set(ids);
      if ([...current.keys()].every((id) => keep.has(id))) return current;
      return new Map([...current].filter(([id]) => keep.has(id)));
    });
  }, []);
  return { drafts, open, change, close, prune };
}

export function RowActions({ row, apply, busy, editing, onEdit }: {
  row: IntakeRow; apply: ApplyOps; busy: boolean; editing: boolean; onEdit: () => void;
}) {
  const { sending, error, run } = useApplied(apply);
  const locked = busy || sending;
  const editButton = useRef<HTMLButtonElement>(null);
  const toggleButton = useRef<HTMLButtonElement>(null);
  const wasEditing = useRef(editing);
  // When the form closes the Edit button of this row comes back and takes the focus; if the row was excluded, which
  // closes the form and takes the Edit button away, the focus goes to Restore.
  useEffect(() => {
    if (wasEditing.current && !editing) (editButton.current ?? toggleButton.current)?.focus();
    wasEditing.current = editing;
  }, [editing]);
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <div className="flex flex-nowrap gap-1">
        {!editing && !row.excluded && (
          <Button ref={editButton} type="button" size="sm" variant="ghost" disabled={locked || row.fields === null} onClick={onEdit}>
            {t("intake.row.edit")}
          </Button>
        )}
        {row.origin === "vision" && !row.confirmed && !row.excluded && (
          <Button type="button" size="sm" variant="ghost" disabled={locked} onClick={() => void run([{ op: "confirm", row: row.id }])}>
            {t("intake.row.confirm")}
          </Button>
        )}
        <Button
          ref={toggleButton}
          type="button"
          size="sm"
          variant="ghost"
          disabled={locked}
          onClick={() => void run([{ op: "exclude", row: row.id, excluded: !row.excluded }])}
        >
          {t(row.excluded ? "intake.row.restore" : "intake.row.exclude")}
        </Button>
      </div>
      <EditorError text={error} />
    </div>
  );
}

export function RowForm({ row, kind = "spec", ordinal, edit, apply, busy, onChange, onClose }: {
  row: IntakeRow; kind?: "spec" | "elements"; ordinal: number; edit: RowDraft; apply: ApplyOps; busy: boolean;
  onChange: (field: IntakeField, value: string) => void; onClose: () => void;
}) {
  const id = useId();
  const { sending, error, run } = useApplied(apply);
  const locked = busy || sending;
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => {
    first.current?.focus();
  }, []);
  const fields = kind === "elements" ? ELEMENT_FIELDS : INTAKE_FIELDS;
  const position = edit.snapshot.position !== "" ? edit.snapshot.position : String(ordinal);

  async function save() {
    // Only what the person changed goes; a cleared field goes as an empty string, never as 0.
    const fields: Partial<Record<IntakeField, string>> = {};
    for (const field of (kind === "elements" ? ELEMENT_FIELDS : INTAKE_FIELDS)) if (edit.draft[field] !== edit.snapshot[field]) fields[field] = edit.draft[field];
    if (Object.keys(fields).length === 0) {
      onClose();
      return;
    }
    const result = await run([{ op: "set_fields", row: row.id, fields }]);
    if (result.ok) onClose();
  }

  return (
    <form
      className="flex min-w-0 flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!locked) void save();
      }}
    >
      <fieldset className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <legend className="sr-only">{t("intake.row.fields_of", { position })}</legend>
        {fields.map((field, index) => (
          <FormField key={field} id={`${id}-${field}`} label={fieldLabel(field)} error={undefined}>
            {(aria) => (
              <TextInput
                {...aria}
                ref={index === 0 ? first : undefined}
                className="h-8"
                value={edit.draft[field]}
                onChange={(event) => onChange(field, event.target.value)}
              />
            )}
          </FormField>
        ))}
      </fieldset>
      <div className="flex flex-wrap gap-1">
        <Button type="submit" size="sm" disabled={locked}>
          {t("intake.row.save")}
        </Button>
        <Button type="button" size="sm" variant="ghost" disabled={sending} onClick={onClose}>
          {t("intake.row.cancel_edit")}
        </Button>
      </div>
      <EditorError text={error} />
    </form>
  );
}
