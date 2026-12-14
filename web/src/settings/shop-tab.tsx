import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";

import { type ApiError, apiFetch, errorText } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, BlockFrame, ErrorLine } from "../components/block";
import { type Failure, failureOf, NO_FAILURE, rowPaths, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Table } from "../components/table";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { resetShopTimezone } from "../inquiries/shop-timezone";
import { BlockReasonsBlock } from "./block-reasons-block";
import { DemoReset } from "./demo-reset";
import { hourlyBreaks, sortBreaks } from "./hourly-breaks";

// GET /shop. PUT /shop takes {name, timezone, shift_start, unpaid_breaks}: country and currency are not edited here,
// the start date (PUT /shop/started-on) and the decision term (PUT /shop/decision-ttl) have a PUT of their own.
export type Shop = {
  name: string;
  timezone: string;
  country: string;
  currency: string;
  unpaid_breaks: [string, string][];
  shift_start: string | null;
  started_on: string | null;
  decision_ttl_days: number;
};

type FormProps = { shop: Shop; saved: boolean; onEdit: () => void; onSaved: () => void };

type Break = { start: string; end: string };
type ShopValues = { name: string; timezone: string; shiftStart: string; breaks: Break[] };

// The shop form starts from the values of the shop, or from empty fields while there is no shop yet.
type ShopFormProps = Omit<FormProps, "shop"> & { initial: ShopValues };

// Column lengths of shop_settings.name and .timezone: a longer text would fail in the database without a field.
const NAME_MAX = 255;
const TIMEZONE_MAX = 64;
// A value of the native time input: "12:00", with seconds only if the browser adds them.
const TIME = /^\d{2}:\d{2}(?::\d{2})?$/;
const BREAKS = "unpaid_breaks.";

function valuesOf(shop: Shop): ShopValues {
  return {
    name: shop.name,
    timezone: shop.timezone,
    shiftStart: shop.shift_start ?? "",
    breaks: shop.unpaid_breaks.map(([start, end]) => ({ start, end })),
  };
}

// PUT /shop creates the shop as well as it changes it: a fresh install starts from empty fields.
const NEW_SHOP: ShopValues = { name: "", timezone: "", shiftStart: "", breaks: [] };

// The PUT /shop body and nothing else. An empty name or zone is not sent: it comes back as a 422 "missing" at its field.
function bodyOf(values: ShopValues): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  const name = values.name.trim();
  const timezone = values.timezone.trim();
  const shiftStart = values.shiftStart.trim();
  if (name !== "") body.name = name;
  if (timezone !== "") body.timezone = timezone;
  body.shift_start = shiftStart === "" ? null : shiftStart.slice(0, 5);
  body.unpaid_breaks = values.breaks.map((item) => [item.start, item.end]);
  return body;
}

function seconds(time: string): string {
  return time.length === 5 ? `${time}:00` : time;
}

// The server reads every break as a pair of times and a break that ends before it starts subtracts nothing: an empty or
// unreadable time and a reversed pair are marked at their field, and nothing leaves.
function breakFields(breaks: Break[]): Record<string, string> {
  const fields: Record<string, string> = {};
  breaks.forEach((item, row) => {
    const start = `${BREAKS}${row}.0`;
    const end = `${BREAKS}${row}.1`;
    if (!TIME.test(item.start)) fields[start] = t(item.start === "" ? "field.missing" : "field.invalid");
    if (!TIME.test(item.end)) fields[end] = t(item.end === "" ? "field.missing" : "field.invalid");
    else if (TIME.test(item.start) && seconds(item.end) <= seconds(item.start)) fields[end] = t("settings.shop.break_order");
  });
  return fields;
}

// A 422 of the server reaches the name, the zone or a time of a break; a zone the server does not know comes by code
// (invalid_timezone) and goes to the zone field too.
function shopFailure(caught: unknown, breaks: number): Failure {
  const inRow = rowPaths(breaks, ["0", "1"]);
  const failure = failureOf(
    caught,
    (path) =>
      path === "name"
      || path === "timezone"
      || path === "shift_start"
      || (path.startsWith(BREAKS) && inRow(path.slice(BREAKS.length))),
  );
  if (failure.form?.code === "invalid_timezone") return { fields: { timezone: errorText(failure.form) }, form: null };
  return failure;
}

function SavedLine({ saved }: { saved: boolean }) {
  if (!saved) return null;
  return (
    <p role="status" className="text-sm text-text-primary">
      {t("editor.saved")}
    </p>
  );
}

// Minutes of a short break: a whole number, 1 to 59.
const MINUTES = /^\d{1,2}$/;

type HourlyProps = { breaks: Break[]; shiftStart: string; onAdd: (made: Break[]) => void };

// "Split by hours": the shift and the minutes per hour give a break at the end of every hour. The rows join the list of
// the form and are saved with it; an hour that already has a break (the lunch) is skipped.
function HourlyBreaks({ breaks, shiftStart, onAdd }: HourlyProps) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [start, setStart] = useState(shiftStart !== "" ? shiftStart.slice(0, 5) : "08:00");
  const [end, setEnd] = useState("17:00");
  const [minutes, setMinutes] = useState("10");
  const [note, setNote] = useState<{ error: boolean; text: string } | null>(null);

  if (!open) {
    return (
      <Button
        type="button"
        size="sm"
        variant="outline"
        onClick={() => {
          setStart(shiftStart !== "" ? shiftStart.slice(0, 5) : "08:00");
          setOpen(true);
        }}
      >
        {t("settings.shop.hourly_open")}
      </Button>
    );
  }

  function add() {
    const length = MINUTES.test(minutes.trim()) ? Number.parseInt(minutes.trim(), 10) : Number.NaN;
    const made = hourlyBreaks(start, end, length, breaks);
    if (made === null) {
      setNote({ error: true, text: t("settings.shop.hourly_invalid") });
      return;
    }
    if (made.length === 0) {
      setNote({ error: false, text: t("settings.shop.hourly_none") });
      return;
    }
    onAdd(made);
    setNote({ error: false, text: t("settings.shop.hourly_added", { count: made.length }) });
  }

  return (
    <div
      role="group"
      aria-label={t("settings.shop.hourly_open")}
      className="flex w-full flex-col gap-2 rounded border border-outline p-3"
    >
      <p className="text-sm text-text-secondary">{t("settings.shop.hourly_hint")}</p>
      <div className="flex flex-wrap items-end gap-3">
        <FormField id={`${id}-shift-start`} label={t("settings.shop.hourly_shift_start")} error={undefined}>
          {(aria) => (
            <TextInput
              {...aria}
              type="time"
              className="h-8 w-32"
              value={start}
              onChange={(event) => setStart(event.target.value)}
            />
          )}
        </FormField>
        <FormField id={`${id}-shift-end`} label={t("settings.shop.hourly_shift_end")} error={undefined}>
          {(aria) => (
            <TextInput
              {...aria}
              type="time"
              className="h-8 w-32"
              value={end}
              onChange={(event) => setEnd(event.target.value)}
            />
          )}
        </FormField>
        <FormField id={`${id}-minutes`} label={t("settings.shop.hourly_minutes")} error={undefined}>
          {(aria) => (
            <TextInput
              {...aria}
              type="number"
              inputMode="numeric"
              min={1}
              max={59}
              step={1}
              className="h-8 w-24 text-right"
              value={minutes}
              onChange={(event) => setMinutes(event.target.value)}
            />
          )}
        </FormField>
        <Button type="button" size="sm" onClick={add}>
          {t("settings.shop.hourly_add")}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={() => setOpen(false)}>
          {t("settings.shop.hourly_close")}
        </Button>
      </div>
      {note !== null && (
        <p role={note.error ? "alert" : "status"} className="text-sm text-text-primary">
          {note.text}
        </p>
      )}
    </div>
  );
}

function ShopForm({ initial, saved, onEdit, onSaved }: ShopFormProps) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [values, setValues] = useState<ShopValues>(initial);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  function change(patch: Partial<ShopValues>) {
    setValues((previous) => ({ ...previous, ...patch }));
    onEdit();
  }

  function changeBreak(index: number, patch: Partial<Break>) {
    setValues((previous) => ({
      ...previous,
      breaks: previous.breaks.map((item, at) => (at === index ? { ...item, ...patch } : item)),
    }));
    onEdit();
  }

  function addBreak() {
    setValues((previous) => ({ ...previous, breaks: [...previous.breaks, { start: "", end: "" }] }));
    onEdit();
  }

  // The made rows join the list in the order of the day; row errors of the old order no longer point at their rows.
  function addHourly(made: Break[]) {
    setValues((previous) => ({ ...previous, breaks: sortBreaks([...previous.breaks, ...made]) }));
    setFailure(NO_FAILURE);
    onEdit();
  }

  function removeBreak(index: number) {
    setValues((previous) => ({ ...previous, breaks: previous.breaks.filter((_, at) => at !== index) }));
    onEdit();
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    const fields = breakFields(values.breaks);
    if (values.shiftStart.trim() !== "" && !TIME.test(values.shiftStart.trim())) {
      fields.shift_start = t("field.invalid");
    }
    if (Object.keys(fields).length > 0) {
      setFailure({ fields, form: null });
      return;
    }
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      await apiFetch("/shop", { method: "PUT", json: bodyOf(values) });
      resetShopTimezone();
      onSaved();
    } catch (caught) {
      setFailure(shopFailure(caught, values.breaks.length));
    } finally {
      setSending(false);
    }
  }

  const cell = (index: number, part: 0 | 1) => {
    const key = part === 0 ? "start" : "end";
    const column = t(part === 0 ? "settings.shop.break_start" : "settings.shop.break_end");
    return (
      <FormField id={`${id}-break-${index}-${part}`} error={failure.fields[`${BREAKS}${index}.${part}`]}>
        {(aria) => (
          <TextInput
            {...aria}
            aria-label={t("editor.cell", { column, row: index + 1 })}
            type="time"
            className="h-8 w-32"
            value={values.breaks[index]?.[key] ?? ""}
            onChange={(event) => changeBreak(index, { [key]: event.target.value })}
          />
        )}
      </FormField>
    );
  };

  return (
    <form
      ref={formRef}
      noValidate
      aria-label={t("settings.shop.title")}
      onSubmit={submit}
      className="flex flex-col gap-4"
    >
      {failure.form !== null && <ErrorLine error={failure.form} />}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <FormField id={`${id}-name`} label={t("settings.shop.name")} error={failure.fields.name}>
          {(aria) => (
            <TextInput
              {...aria}
              required
              maxLength={NAME_MAX}
              value={values.name}
              onChange={(event) => change({ name: event.target.value })}
            />
          )}
        </FormField>
        <FormField
          id={`${id}-timezone`}
          label={t("settings.shop.timezone")}
          hint={t("settings.shop.timezone_hint")}
          error={failure.fields.timezone}
        >
          {(aria) => (
            <TextInput
              {...aria}
              required
              maxLength={TIMEZONE_MAX}
              autoComplete="off"
              spellCheck={false}
              value={values.timezone}
              onChange={(event) => change({ timezone: event.target.value })}
            />
          )}
        </FormField>
      </div>
      <FormField
        id={`${id}-shift-start`}
        label={t("settings.shop.shift_start")}
        hint={t("settings.shop.shift_start_hint")}
        error={failure.fields.shift_start}
      >
        {(aria) => (
          <TextInput
            {...aria}
            type="time"
            className="w-32"
            value={values.shiftStart}
            onChange={(event) => change({ shiftStart: event.target.value })}
          />
        )}
      </FormField>
      <fieldset className="flex min-w-0 flex-col gap-2">
        <legend className="mb-1 text-sm font-medium text-text-primary">{t("settings.shop.breaks")}</legend>
        <p className="text-sm text-text-secondary">{t("settings.shop.breaks_hint")}</p>
        {values.breaks.length === 0 ? (
          <p className="text-sm text-text-secondary">{t("settings.shop.no_breaks")}</p>
        ) : (
          <Table
            caption={t("settings.shop.breaks")}
            columns={[
              { key: "start", label: t("settings.shop.break_start") },
              { key: "end", label: t("settings.shop.break_end") },
              { key: "actions", label: t("editor.actions") },
            ]}
            rows={values.breaks.map((_, index) => ({
              start: cell(index, 0),
              end: cell(index, 1),
              actions: (
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  aria-label={t("editor.remove_row", { row: index + 1 })}
                  onClick={() => removeBreak(index)}
                >
                  {t("editor.remove")}
                </Button>
              ),
            }))}
          />
        )}
        <div className="flex flex-wrap items-start gap-2">
          <Button type="button" size="sm" variant="outline" onClick={addBreak}>
            {t("settings.shop.add_break")}
          </Button>
          <HourlyBreaks breaks={values.breaks} shiftStart={values.shiftStart} onAdd={addHourly} />
        </div>
      </fieldset>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" disabled={sending}>
          {sending ? t("editor.saving") : t("settings.shop.save")}
        </Button>
        <SavedLine saved={saved} />
      </div>
    </form>
  );
}

// The start date goes by its own PUT /shop/started-on {started_on}. A day after the shop date is refused by code
// (started_on_in_future): the words go to the date field.
function StartedOnForm({ shop, saved, onEdit, onSaved }: FormProps) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [value, setValue] = useState(shop.started_on ?? "");
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    if (value === "") {
      setFailure({ fields: { started_on: t("field.missing") }, form: null });
      return;
    }
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      await apiFetch("/shop/started-on", { method: "PUT", json: { started_on: value } });
      onSaved();
    } catch (caught) {
      const failed = failureOf(caught, (path) => path === "started_on");
      setFailure(
        failed.form?.code === "started_on_in_future"
          ? { fields: { started_on: errorText(failed.form) }, form: null }
          : failed,
      );
    } finally {
      setSending(false);
    }
  }

  return (
    <form
      ref={formRef}
      noValidate
      aria-label={t("settings.shop.started_on_title")}
      onSubmit={submit}
      className="flex flex-col gap-3"
    >
      {failure.form !== null && <ErrorLine error={failure.form} />}
      <FormField
        id={`${id}-started_on`}
        label={t("settings.shop.started_on")}
        hint={t("settings.shop.started_on_hint")}
        error={failure.fields.started_on}
      >
        {(aria) => (
          <TextInput
            {...aria}
            type="date"
            className="w-44"
            value={value}
            onChange={(event) => {
              setValue(event.target.value);
              onEdit();
            }}
          />
        )}
      </FormField>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" disabled={sending}>
          {sending ? t("editor.saving") : t("settings.shop.started_on_save")}
        </Button>
        <SavedLine saved={saved} />
      </div>
    </form>
  );
}

// The decision term is a whole number of days, 1 to 365 (DecisionTtlInput): it is checked before the send, so 0 or 366
// never leaves, and goes as an integer. A count of days, not money: it may pass through parseInt.
const DAYS = /^\d{1,3}$/;

function daysOf(text: string): number | null {
  const trimmed = text.trim();
  if (!DAYS.test(trimmed)) return null;
  const days = Number.parseInt(trimmed, 10);
  return days >= 1 && days <= 365 ? days : null;
}

function TtlForm({ shop, saved, onEdit, onSaved }: FormProps) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [value, setValue] = useState(String(shop.decision_ttl_days));
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    const days = daysOf(value);
    if (days === null) {
      setFailure({ fields: { days: t("settings.shop.ttl_range") }, form: null });
      return;
    }
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      await apiFetch("/shop/decision-ttl", { method: "PUT", json: { days } });
      onSaved();
    } catch (caught) {
      setFailure(failureOf(caught, (path) => path === "days"));
    } finally {
      setSending(false);
    }
  }

  return (
    <form
      ref={formRef}
      noValidate
      aria-label={t("settings.shop.ttl_title")}
      onSubmit={submit}
      className="flex flex-col gap-3"
    >
      {failure.form !== null && <ErrorLine error={failure.form} />}
      <FormField
        id={`${id}-days`}
        label={t("settings.shop.ttl")}
        hint={t("settings.shop.ttl_hint")}
        error={failure.fields.days}
      >
        {(aria) => (
          <TextInput
            {...aria}
            type="number"
            inputMode="numeric"
            min={1}
            max={365}
            step={1}
            className="w-28 text-right"
            value={value}
            onChange={(event) => {
              setValue(event.target.value);
              onEdit();
            }}
          />
        )}
      </FormField>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" disabled={sending}>
          {sending ? t("editor.saving") : t("settings.shop.ttl_save")}
        </Button>
        <SavedLine saved={saved} />
      </div>
    </form>
  );
}

type Part = "shop" | "started_on" | "ttl";

// A fresh install has no shop: GET /shop answers 404 not_found until the first PUT /shop creates it.
function noShop(error: ApiError | null): boolean {
  return error !== null && error.status === 404 && error.code === "not_found";
}

// The words of a block that waits for the shop: the start date and the term belong to a shop that is not there yet.
function AfterShop({ title }: { title: string }) {
  return (
    <BlockFrame title={title}>
      <p className="text-sm text-text-secondary">{t("settings.shop.after_shop")}</p>
    </BlockFrame>
  );
}

// The shop: name, time zone and unpaid breaks by one PUT, the start date and the decision term each by its own. The
// three blocks share one read of GET /shop. After a save it is read again: the saved block says so and starts from the
// server values, the other two stay in place with what is typed in them. Until the shop exists only its form is open.
export function ShopTab() {
  const shop = useApi<Shop>("/shop");
  const [saved, setSaved] = useState<Part | null>(null);
  // The saved blocks that wait for the read again: a second save during the read joins the first one.
  const [reading, setReading] = useState<readonly Part[]>([]);
  const edit = () => setSaved(null);
  const done = (part: Part) => {
    setSaved(part);
    setReading((parts) => (parts.includes(part) ? parts : [...parts, part]));
    shop.reload();
  };
  // Once the read is back, every saved block has started over from it.
  useEffect(() => {
    if (!shop.loading) setReading((parts) => (parts.length === 0 ? parts : []));
  }, [shop.loading]);
  const stateOf = (part: Part) => ({
    ...shop,
    loading: shop.loading && (shop.data === null || reading.includes(part)),
  });

  const missing = noShop(shop.error);
  return (
    <div className="flex flex-col gap-4">
      {missing ? (
        <BlockFrame title={t("settings.shop.title")}>
          <div className="flex flex-col gap-3">
            <p className="text-sm text-text-secondary">{t("settings.shop.missing")}</p>
            <ShopForm initial={NEW_SHOP} saved={false} onEdit={edit} onSaved={() => done("shop")} />
          </div>
        </BlockFrame>
      ) : (
        <Block title={t("settings.shop.title")} state={stateOf("shop")} empty={() => false} emptyText={t("block.empty")}>
          {(data) => (
            <ShopForm initial={valuesOf(data)} saved={saved === "shop"} onEdit={edit} onSaved={() => done("shop")} />
          )}
        </Block>
      )}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {missing ? (
          <>
            <AfterShop title={t("settings.shop.started_on_title")} />
            <AfterShop title={t("settings.shop.ttl_title")} />
          </>
        ) : (
          <>
            <Block
              title={t("settings.shop.started_on_title")}
              state={stateOf("started_on")}
              empty={() => false}
              emptyText={t("block.empty")}
            >
              {(data) => (
                <StartedOnForm
                  shop={data}
                  saved={saved === "started_on"}
                  onEdit={edit}
                  onSaved={() => done("started_on")}
                />
              )}
            </Block>
            <Block title={t("settings.shop.ttl_title")} state={stateOf("ttl")} empty={() => false} emptyText={t("block.empty")}>
              {(data) => <TtlForm shop={data} saved={saved === "ttl"} onEdit={edit} onSaved={() => done("ttl")} />}
            </Block>
          </>
        )}
      </div>
      <BlockReasonsBlock />
      <DemoReset />
    </div>
  );
}
