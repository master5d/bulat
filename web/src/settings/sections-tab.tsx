import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, type HTMLAttributes, useId, useRef, useState } from "react";

import { apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, BlockFrame, ErrorLine } from "../components/block";
import { Checkbox } from "../components/checkbox";
import {
  decimalText,
  type Failure,
  FieldError,
  failureOf,
  NO_FAILURE,
  useFocusFirstInvalid,
} from "../components/field-error";
import { FormField } from "../components/form-field";
import { Table, type TableColumn } from "../components/table";
import { TextInput } from "../components/text-input";
import { hasKey, t } from "../i18n/t";
import { money } from "../orders/economics-block";
import { dayText, takenAt } from "./settings-format";

// A row of GET /sections, in the order of position. Workdays are a list 0–6, Monday = 0.
export type Section = {
  id: string;
  name: string;
  position: number;
  people: number;
  shift_hours: string;
  auto_approve: boolean;
  planned_rate: string;
  workdays: number[];
};

// A row of GET /sections/{id}/piece-rates: the newest first, as the server sends them; the cockpit does not re-sort.
type PieceRate = { id: string; valid_from: string; unit: string; rate: string };

const WEEKDAYS = [0, 1, 2, 3, 4, 5, 6] as const;
type Weekday = (typeof WEEKDAYS)[number];
// A new section works Monday to Friday, as the server default of SectionInput.
const WORKWEEK: Weekday[] = [0, 1, 2, 3, 4];

// Column lengths of sections.name and piece_rates.unit: a longer text would fail in the database without a field.
const NAME_MAX = 255;
const UNIT_MAX = 16;

const SECTION_COLUMNS: TableColumn[] = [
  { key: "position", label: t("settings.sections.position"), numeric: true },
  { key: "name", label: t("settings.sections.name") },
  { key: "people", label: t("settings.sections.people"), numeric: true },
  { key: "shift_hours", label: t("settings.sections.shift_hours"), numeric: true },
  { key: "workdays", label: t("settings.sections.workdays") },
  { key: "auto_approve", label: t("settings.sections.auto_approve") },
  { key: "planned_rate", label: t("settings.sections.planned_rate"), numeric: true },
  { key: "rates", label: t("settings.sections.rates") },
  { key: "edit", label: t("settings.sections.edit_column") },
];

const RATE_COLUMNS: TableColumn[] = [
  { key: "valid_from", label: t("settings.piece_rates.valid_from") },
  { key: "unit", label: t("settings.piece_rates.unit") },
  { key: "rate", label: t("settings.piece_rates.rate"), numeric: true },
];

function weekdayText(day: number): string {
  const key = `settings.weekday.${day}`;
  return hasKey(key) ? t(key) : String(day);
}

function workdaysText(days: number[]): string {
  return days.length === 0 ? t("settings.sections.no_workdays") : days.map(weekdayText).join(t("settings.join"));
}

// "8.00" → "8,00": the hours stay the string of the server, only the decimal mark is the Russian one.
function hoursText(value: string): string {
  return value.replace(".", ",");
}

// The text fields of SectionInput as the form keeps them; the workdays and the approval flag live apart.
type SectionTexts = { name: string; position: string; people: string; shift_hours: string; planned_rate: string };
type TextName = keyof SectionTexts;

const EMPTY_TEXTS: SectionTexts = { name: "", position: "", people: "", shift_hours: "", planned_rate: "" };

// The texts of a section under edit: the strings of the server as they are, the counts as their digits.
function textsOf(section: Section): SectionTexts {
  return {
    name: section.name,
    position: String(section.position),
    people: String(section.people),
    shift_hours: section.shift_hours,
    planned_rate: section.planned_rate,
  };
}

function isWeekday(day: number): day is Weekday {
  return (WEEKDAYS as readonly number[]).includes(day);
}
const SECTION_FIELDS: readonly string[] = ["name", "position", "people", "shift_hours", "planned_rate", "workdays"];
const COUNT = /^-?\d+$/;

// Position and people are integers of SectionInput: a count goes as a JSON integer when it reads as one, anything else
// goes as typed, so the server marks it at its field. Counts, not money: they may pass through parseInt.
function countOf(text: string): number | string {
  return COUNT.test(text) ? Number.parseInt(text, 10) : text;
}

// The POST /sections (and PUT /sections/{id}) body {name, position, people, shift_hours, workdays, auto_approve, planned_rate}: the hours and the
// rate go as strings, never through Number; an empty field is not sent and comes back as a 422 "missing" at its field.
function sectionBody(texts: SectionTexts, workdays: Weekday[], autoApprove: boolean): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  const name = texts.name.trim();
  const position = texts.position.trim();
  const people = texts.people.trim();
  const hours = decimalText(texts.shift_hours);
  const rate = decimalText(texts.planned_rate);
  if (name !== "") body.name = name;
  if (position !== "") body.position = countOf(position);
  if (people !== "") body.people = countOf(people);
  if (hours !== "") body.shift_hours = hours;
  body.workdays = WEEKDAYS.filter((day) => workdays.includes(day));
  body.auto_approve = autoApprove;
  if (rate !== "") body.planned_rate = rate;
  return body;
}

// The form of a new section, or with `section` the form of its edit: the same fields and checks, the body replaces
// every field of the section (PUT /sections/{id}). Cancel of an edit sends nothing.
function SectionForm({ section, onDone, onCancel }: { section?: Section; onDone: () => void; onCancel?: () => void }) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const editing = section !== undefined;
  const [texts, setTexts] = useState<SectionTexts>(() => (editing ? textsOf(section) : EMPTY_TEXTS));
  const [workdays, setWorkdays] = useState<Weekday[]>(() => (editing ? section.workdays.filter(isWeekday) : WORKWEEK));
  const [autoApprove, setAutoApprove] = useState(() => section?.auto_approve ?? false);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  const [created, setCreated] = useState<string | null>(null);
  useFocusFirstInvalid(formRef, failure);

  function setText(name: TextName, value: string) {
    setTexts((previous) => ({ ...previous, [name]: value }));
    setCreated(null);
  }

  function toggle(day: Weekday, on: boolean) {
    setWorkdays((previous) => (on ? [...previous, day] : previous.filter((item) => item !== day)));
    setCreated(null);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    setSending(true);
    setFailure(NO_FAILURE);
    setCreated(null);
    try {
      const json = sectionBody(texts, workdays, autoApprove);
      if (editing) {
        await apiFetch<Section>(`/sections/${section.id}`, { method: "PUT", json });
        onDone();
        return;
      }
      const made = await apiFetch<Section>("/sections", { method: "POST", json });
      setTexts(EMPTY_TEXTS);
      setWorkdays(WORKWEEK);
      setAutoApprove(false);
      setCreated(made.name);
      onDone();
    } catch (caught) {
      const failed = failureOf(caught, (path) => SECTION_FIELDS.includes(path));
      setFailure(takenAt(failed, "name", t("settings.sections.taken")));
    } finally {
      setSending(false);
    }
  }

  const text = (
    name: TextName,
    label: string,
    extra: { inputMode?: "numeric" | "decimal"; maxLength?: number; hint?: string } = {},
  ) => {
    const { hint, ...input } = extra;
    return (
      <FormField id={`${id}-${name}`} label={label} hint={hint} error={failure.fields[name]}>
        {(aria) => (
          <TextInput {...aria} {...input} required value={texts[name]} onChange={(event) => setText(name, event.target.value)} />
        )}
      </FormField>
    );
  };

  // An error of the workdays marks every box and is read with each of them.
  const daysError = failure.fields.workdays;
  const daysErrorId = `${id}-workdays-error`;
  const daysAria: HTMLAttributes<HTMLInputElement> =
    daysError === undefined ? {} : { "aria-invalid": true, "aria-describedby": daysErrorId };

  const formName = editing ? t("settings.sections.edit_title", { name: section.name }) : t("settings.sections.new");
  const rateHint = editing
    ? `${t("order_form.money_hint")} ${t("settings.sections.rate_edit_hint")}`
    : t("order_form.money_hint");

  return (
    <form
      ref={formRef}
      noValidate
      aria-label={formName}
      onSubmit={submit}
      className="flex flex-col gap-4"
    >
      {failure.form !== null && <ErrorLine error={failure.form} />}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        {text("name", t("settings.sections.name_label"), { maxLength: NAME_MAX })}
        {text("position", t("settings.sections.position_label"), {
          inputMode: "numeric",
          hint: t("settings.sections.position_hint"),
        })}
        {text("people", t("settings.sections.people_label"), { inputMode: "numeric" })}
        {text("shift_hours", t("settings.sections.shift_hours"), {
          inputMode: "decimal",
          hint: t("settings.sections.shift_hours_hint"),
        })}
        {text("planned_rate", t("settings.sections.planned_rate_label"), {
          inputMode: "decimal",
          hint: rateHint,
        })}
      </div>
      <fieldset className="flex min-w-0 flex-col gap-1">
        <legend className="mb-1 text-sm font-medium text-text-primary">{t("settings.sections.workdays")}</legend>
        <div className="flex flex-wrap gap-x-4">
          {WEEKDAYS.map((day) => (
            <Checkbox
              key={day}
              {...daysAria}
              label={t(`settings.weekday.${day}`)}
              checked={workdays.includes(day)}
              onChange={(event) => toggle(day, event.target.checked)}
            />
          ))}
        </div>
        <FieldError id={daysErrorId} text={daysError} />
      </fieldset>
      <Checkbox
        label={t("settings.sections.auto_approve_label")}
        checked={autoApprove}
        onChange={(event) => {
          setAutoApprove(event.target.checked);
          setCreated(null);
        }}
      />
      <div className="flex flex-wrap items-center gap-2">
        {editing ? (
          <>
            <Button type="submit" size="sm" disabled={sending}>
              {sending ? t("settings.sections.saving") : t("settings.sections.save")}
            </Button>
            <Button type="button" size="sm" variant="outline" disabled={sending} onClick={onCancel}>
              {t("settings.sections.cancel")}
            </Button>
          </>
        ) : (
          <Button type="submit" size="sm" disabled={sending}>
            {sending ? t("settings.sections.creating") : t("settings.sections.create")}
          </Button>
        )}
        {created !== null && (
          <p role="status" className="text-sm text-text-primary">
            {t("settings.sections.created", { name: created })}
          </p>
        )}
      </div>
    </form>
  );
}

type RateTexts = { valid_from: string; unit: string; rate: string };
type RateName = keyof RateTexts;

const EMPTY_RATE: RateTexts = { valid_from: "", unit: "", rate: "" };
const RATE_FIELDS: readonly string[] = ["valid_from", "unit", "rate"];

// The POST body {valid_from, unit, rate}: the rate goes as a string; an empty field is not sent.
function rateBody(texts: RateTexts): Record<string, string> {
  const body: Record<string, string> = {};
  const unit = texts.unit.trim();
  const rate = decimalText(texts.rate);
  if (texts.valid_from !== "") body.valid_from = texts.valid_from;
  if (unit !== "") body.unit = unit;
  if (rate !== "") body.rate = rate;
  return body;
}

// A new piece rate of the section is a new row from its day: the history is not edited after the fact, as in the API.
function PieceRateForm({ sectionId, onAdded }: { sectionId: string; onAdded: () => void }) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [texts, setTexts] = useState<RateTexts>(EMPTY_RATE);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  const [added, setAdded] = useState(false);
  useFocusFirstInvalid(formRef, failure);

  function setText(name: RateName, value: string) {
    setTexts((previous) => ({ ...previous, [name]: value }));
    setAdded(false);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    setSending(true);
    setFailure(NO_FAILURE);
    setAdded(false);
    try {
      await apiFetch(`/sections/${sectionId}/piece-rates`, { method: "POST", json: rateBody(texts) });
      setTexts(EMPTY_RATE);
      setAdded(true);
      onAdded();
    } catch (caught) {
      const failed = failureOf(caught, (path) => RATE_FIELDS.includes(path));
      setFailure(takenAt(failed, "valid_from", t("settings.piece_rates.taken")));
    } finally {
      setSending(false);
    }
  }

  const field = (name: RateName) => ({ id: `${id}-${name}`, error: failure.fields[name] });

  return (
    <form
      ref={formRef}
      noValidate
      aria-label={t("settings.piece_rates.new")}
      onSubmit={submit}
      className="flex flex-col gap-3"
    >
      {failure.form !== null && <ErrorLine error={failure.form} />}
      <p className="text-sm text-text-secondary">{t("settings.history_hint")}</p>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <FormField {...field("valid_from")} label={t("settings.piece_rates.valid_from")}>
          {(aria) => (
            <TextInput
              {...aria}
              type="date"
              required
              value={texts.valid_from}
              onChange={(event) => setText("valid_from", event.target.value)}
            />
          )}
        </FormField>
        <FormField {...field("unit")} label={t("settings.piece_rates.unit")} hint={t("settings.piece_rates.unit_hint")}>
          {(aria) => (
            <TextInput
              {...aria}
              required
              maxLength={UNIT_MAX}
              value={texts.unit}
              onChange={(event) => setText("unit", event.target.value)}
            />
          )}
        </FormField>
        <FormField {...field("rate")} label={t("settings.piece_rates.rate")} hint={t("order_form.money_hint")}>
          {(aria) => (
            <TextInput
              {...aria}
              required
              inputMode="decimal"
              value={texts.rate}
              onChange={(event) => setText("rate", event.target.value)}
            />
          )}
        </FormField>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" disabled={sending}>
          {sending ? t("settings.adding") : t("settings.piece_rates.add")}
        </Button>
        {added && (
          <p role="status" className="text-sm text-text-primary">
            {t("settings.added")}
          </p>
        )}
      </div>
    </form>
  );
}

// The piece rates of one section: the history as the server sends it (the newest first) next to the form of a new rate.
function PieceRates({ section }: { section: Section }) {
  const rates = useApi<PieceRate[]>(`/sections/${section.id}/piece-rates`);
  const title = t("settings.piece_rates.title_of", { name: section.name });
  return (
    <section aria-label={title} className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <Block title={title} state={rates} empty={(data) => data.length === 0} emptyText={t("settings.piece_rates.empty")}>
        {(data) => (
          <Table
            caption={title}
            columns={RATE_COLUMNS}
            rows={data.map((rate) => ({
              valid_from: <span className="tabular-nums">{dayText(rate.valid_from)}</span>,
              unit: rate.unit,
              rate: money(rate.rate),
            }))}
          />
        )}
      </Block>
      <BlockFrame title={t("settings.piece_rates.new")}>
        <PieceRateForm sectionId={section.id} onAdded={rates.reload} />
      </BlockFrame>
    </section>
  );
}

// Sections of the shop: the list with workdays, the piece rates of the chosen section and the form of a new section.
// The no_effective_rate words of the morning screen lead here (/settings?tab=sections).
export function SectionsTab() {
  const sections = useApi<Section[]>("/sections");
  const [chosen, setChosen] = useState<string | null>(null);
  // The section under edit is held here, not looked up in the list: a failed read of the list (data null) must not
  // unmount the form with what the owner has typed.
  const [edited, setEdited] = useState<Section | null>(null);
  const section = sections.data?.find((item) => item.id === chosen) ?? null;
  return (
    <div className="flex flex-col gap-4">
      <Block
        title={t("settings.sections.title")}
        state={sections}
        empty={(data) => data.length === 0}
        emptyText={t("settings.sections.empty")}
      >
        {(data) => (
          <Table
            caption={t("settings.sections.title")}
            columns={SECTION_COLUMNS}
            rows={data.map((item) => ({
              position: item.position,
              name: item.name,
              people: item.people,
              shift_hours: hoursText(item.shift_hours),
              workdays: workdaysText(item.workdays),
              auto_approve: item.auto_approve ? t("settings.sections.auto_yes") : t("settings.sections.auto_no"),
              planned_rate: money(item.planned_rate),
              rates: (
                <Button
                  type="button"
                  size="sm"
                  variant={item.id === chosen ? "secondary" : "outline"}
                  aria-pressed={item.id === chosen}
                  aria-label={t("settings.sections.rates_for", { name: item.name })}
                  onClick={() => setChosen(item.id)}
                >
                  {t("settings.sections.show_rates")}
                </Button>
              ),
              edit: (
                <Button
                  type="button"
                  size="sm"
                  variant={item.id === edited?.id ? "secondary" : "outline"}
                  aria-pressed={item.id === edited?.id}
                  aria-label={t("settings.sections.edit_for", { name: item.name })}
                  onClick={() => setEdited(item)}
                >
                  {t("settings.sections.edit")}
                </Button>
              ),
            }))}
          />
        )}
      </Block>
      {edited !== null && (
        <BlockFrame title={t("settings.sections.edit_title", { name: edited.name })}>
          <SectionForm
            key={edited.id}
            section={edited}
            onDone={() => {
              setEdited(null);
              sections.reload();
            }}
            onCancel={() => setEdited(null)}
          />
        </BlockFrame>
      )}
      {section === null ? (
        <BlockFrame title={t("settings.piece_rates.title")}>
          <p className="text-sm text-text-secondary">{t("settings.piece_rates.choose")}</p>
        </BlockFrame>
      ) : (
        <PieceRates key={section.id} section={section} />
      )}
      <BlockFrame title={t("settings.sections.new")}>
        <SectionForm onDone={sections.reload} />
      </BlockFrame>
    </div>
  );
}
