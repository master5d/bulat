import { Ban, Box, Eye, FileText, Pencil } from "lucide-react";
import { type ReactNode, useEffect } from "react";

import { StatusBadge } from "../components/status-badge";
import { Table, type TableColumn, type TableRow } from "../components/table";
import { t } from "../i18n/t";
import { projectFileUrl } from "./api";
import { fieldLabel, flagText } from "./labels";
import { RowActions, RowForm, useRowEdits } from "./row-editor";
import { ColumnSelect, TableEditor, useColumnChoices } from "./table-editor";
import {
  type ApplyOps,
  INTAKE_FIELDS,
  ELEMENT_FIELDS,
  type IntakeField,
  type IntakeFlag,
  type IntakeRow,
  type IntakeTable as Table_,
} from "./types";

const NUMERIC_FIELDS: readonly IntakeField[] = ["length", "quantity", "weight", "total"];

// A flag is words, an icon and the caption of what it does to the accept: never the color alone.
export function FlagMark({ flag }: { flag: IntakeFlag }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2 text-dense">
      <StatusBadge
        tone={flag.blocking ? "critical" : "warning"}
        label={t(flag.blocking ? "intake.flags.blocking" : "intake.flags.non_blocking")}
      />
      <span>{flagText(flag.code)}</span>
    </span>
  );
}

function Source({ row }: { row: IntakeRow }) {
  const { Icon, key } = row.edited
    ? { Icon: Pencil, key: "intake.origin.edited" as const }
    : row.origin === "vision"
      ? { Icon: Eye, key: "intake.origin.vision" as const }
      : row.origin === "step"
        ? { Icon: Box, key: "intake.origin.step" as const }
        : { Icon: FileText, key: "intake.origin.text" as const };
  return (
    <span data-origin={row.edited ? "edited" : row.origin} className="inline-flex items-center gap-1 text-dense text-text-primary">
      <Icon aria-hidden="true" className="size-4 shrink-0 text-text-secondary" />
      <span>{t(key)}</span>
    </span>
  );
}

function State({ row }: { row: IntakeRow }) {
  if (!row.confirmed && !row.excluded) return null;
  return (
    <span className="inline-flex flex-wrap items-center gap-x-3">
      {row.confirmed && <StatusBadge tone="good" label={t("intake.row.confirmed")} />}
      {row.excluded && (
        <span className="inline-flex items-center gap-1 text-sm text-text-primary">
          <Ban aria-hidden="true" className="size-4 shrink-0 text-text-secondary" />
          <span>{t("intake.row.excluded")}</span>
        </span>
      )}
    </span>
  );
}

// Absent is not zero: an empty cell says so in words.
function cellText(value: string | null | undefined): ReactNode {
  return value === undefined || value === null || value === "" ? (
    <span className="text-text-secondary">{t("intake.no_value")}</span>
  ) : value;
}

function noteCell(row: IntakeRow): ReactNode {
  const note = row.note?.trim() ?? "";
  const material = row.material?.trim() ?? "";
  if (note === "" && material === "") return cellText("");
  return (
    <span className="flex flex-col">
      {note !== "" && <span>{note}</span>}
      {material !== "" && <span className="text-dense text-text-secondary">{material}</span>}
    </span>
  );
}

function columnsOf(
  table: Table_, withActions: boolean, headerOf?: (index: number) => ReactNode,
): { columns: TableColumn[]; cells: (row: IntakeRow) => Record<string, ReactNode> } {
  const isStep = table.rows.some((row) => row.origin === "step");
  const hasNote = table.rows.some((row) => Boolean(row.note?.trim() || row.material?.trim()));
  const lead: TableColumn = isStep
    ? { key: "page", label: t("intake.col.part") }
    : { key: "page", label: t("intake.col.page"), numeric: true };
  const noteCol: TableColumn[] = hasNote ? [{ key: "note", label: t("intake.col.note") }] : [];
  const tail: TableColumn[] = [
    ...noteCol,
    { key: "source", label: t("intake.col.source") },
    { key: "state", label: t("intake.col.state") },
    { key: "flags", label: t("intake.col.flags") },
    ...(withActions ? [{ key: "actions", label: t("intake.col.actions") }] : []),
  ];
  if (table.kind !== "unknown") {
    const selected = table.kind === "elements" ? ELEMENT_FIELDS : INTAKE_FIELDS;
    const fields = selected.map((field): TableColumn => ({
      key: field, label: fieldLabel(field), numeric: NUMERIC_FIELDS.includes(field),
    }));
    return {
      columns: [lead, ...fields, ...tail],
      cells: (row) => ({
        ...Object.fromEntries(selected.map((field) => [field, cellText(row.fields?.[field])])),
        ...(hasNote ? { note: noteCell(row) } : {}),
      }),
    };
  }
  const width = Math.max(table.header.length, ...table.rows.map((row) => row.cells.length));
  const indexes = Array.from({ length: width }, (_, index) => index);
  const raw = indexes.map((index): TableColumn => ({
    key: `c${index}`, label: table.header[index] || t("intake.col.cell", { n: index + 1 }),
    ...(headerOf === undefined ? {} : { header: headerOf(index) }),
  }));
  return {
    columns: [lead, ...raw, ...tail],
    cells: (row) => ({
      ...Object.fromEntries(indexes.map((index) => [`c${index}`, cellText(row.cells[index])])),
      ...(hasNote ? { note: noteCell(row) } : {}),
    }),
  };
}

export function IntakeTable({ table, flags, tableFlags, editable, inquiryId, fileId, apply, busy }: {
  table: Table_; flags: IntakeFlag[]; tableFlags: IntakeFlag[]; editable: boolean; inquiryId: string; fileId: string;
  apply: ApplyOps; busy: boolean;
}) {
  const rowActions = editable && table.kind !== "unknown";
  const edits = useRowEdits();
  const { prune } = edits;
  // A row that has left the view takes its form with it.
  useEffect(() => {
    // An excluded row has no form either: Save would send set_fields to a row that is out of the sheet.
    prune(table.rows.filter((row) => !row.excluded).map((row) => row.id));
  }, [table.rows, prune]);
  const columnChoices = useColumnChoices(table);
  const mapping = editable && table.kind === "unknown";
  // A raw column the table has a header for gets the select of its field.
  const headerOf = mapping
    ? (index: number): ReactNode =>
        index < table.header.length ? (
          <ColumnSelect
            fields={columnChoices.fields}
            header={table.header[index] ?? ""}
            index={index}
            value={columnChoices.choices[index] ?? ""}
            onChange={(value) => columnChoices.choose(index, value)}
            disabled={busy}
          />
        ) : undefined
    : undefined;
  const { columns, cells } = columnsOf(table, rowActions, headerOf);
  // A table read from a scan has no title of its own: the heading says where it came from.
  const heading = table.title !== "" ? table.title : table.kind === "spec" && table.mark !== null
    ? t("intake.table.untitled_spec", { page: table.page, mark: table.mark })
    : t("intake.table.untitled", { page: table.page });
  const isStep = table.rows.some((row) => row.origin === "step");
  const rowIndex = new Map(table.rows.map((row, index) => [row.id, index + 1]));
  const rowFlags = (row: IntakeRow) => flags.filter((flag) => flag.row === row.id);
  // The flagged rows go first; the order inside each group is the order of the PDF.
  const ordered = [...table.rows].sort((a, b) => Number(rowFlags(b).length > 0) - Number(rowFlags(a).length > 0));
  const rows: TableRow[] = ordered.map((row) => ({
    page: row.origin === "step" ? (
      <span>{t("intake.row.step_part", { n: row.fields?.position?.trim() || String(rowIndex.get(row.id) ?? 1) })}</span>
    ) : (
      <a
        href={projectFileUrl(inquiryId, fileId, row.page)}
        target="_blank"
        rel="noopener noreferrer"
        aria-label={t("intake.row.page_link", { page: row.page })}
        className="text-primary underline underline-offset-2"
      >
        {row.page}
      </a>
    ),
    ...cells(row),
    source: <Source row={row} />,
    state: <State row={row} />,
    flags: (
      <ul className="space-y-1">
        {rowFlags(row).map((flag, index) => <li key={index}><FlagMark flag={flag} /></li>)}
      </ul>
    ),
    ...(rowActions
      ? {
          actions: (
            <RowActions
              row={row}
              apply={apply}
              busy={busy}
              editing={edits.drafts.has(row.id) && !row.excluded}
              onEdit={() => edits.open(row)}
            />
          ),
        }
      : {}),
  }));
  // A row that has left the view shows no form even before the effect above drops its draft: details follow `ordered`.
  const details = ordered.map((row, index) => {
    const edit = rowActions && !row.excluded ? edits.drafts.get(row.id) : undefined;
    return edit === undefined ? null : (
      <RowForm
        row={row}
        kind={table.kind === "elements" ? "elements" : "spec"}
        ordinal={index + 1}
        edit={edit}
        apply={apply}
        busy={busy}
        onChange={(field, value) => edits.change(row.id, field, value)}
        onClose={() => edits.close(row.id)}
      />
    );
  });
  return (
    <section data-editable={editable ? "true" : "false"} className="space-y-2">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h2 className="text-sm font-semibold text-text-primary">{heading}</h2>
        {!isStep && (
          <a
            href={projectFileUrl(inquiryId, fileId, table.page)}
            target="_blank"
            rel="noopener noreferrer"
            className="text-dense text-primary underline underline-offset-2"
          >
            {t("intake.table.page", { page: table.page })}
          </a>
        )}
        <span className="text-dense text-text-secondary">{t(`intake.table.kind.${table.kind}`)}</span>
        {table.kind === "spec" && (
          <span className="text-dense">
            {table.no_mark === true ? t("intake.table.no_mark_common") : table.mark === null ? t("intake.table.no_mark") : t("intake.table.mark", { mark: table.mark })}
            {table.mark_count !== null && (
              <>{", "}<span className="font-mono tabular-nums">{t("intake.table.mark_count", { count: table.mark_count })}</span></>
            )}
          </span>
        )}
        {table.excluded && (
          <span className="inline-flex items-center gap-1 text-sm text-text-primary">
            <Ban aria-hidden="true" className="size-4 shrink-0 text-text-secondary" />
            <span>{t("intake.table.excluded")}</span>
          </span>
        )}
        {tableFlags.length > 0 && (
          <ul aria-label={t("intake.table.flags")} className="flex flex-wrap gap-x-4 gap-y-1">
            {tableFlags.map((flag, index) => <li key={index}><FlagMark flag={flag} /></li>)}
          </ul>
        )}
      </div>
      {editable && <TableEditor key={table.id} table={table} apply={apply} busy={busy} columns={columnChoices} />}
      <Table caption={heading} columns={columns} rows={rows} rowKeys={ordered.map((row) => row.id)} details={details} />
    </section>
  );
}
