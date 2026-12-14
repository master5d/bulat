import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";

import { apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, BlockFrame, ErrorLine } from "../components/block";
import { type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Table, type TableColumn } from "../components/table";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { dayText, takenAt } from "./settings-format";

// A row of GET /holidays: the day is the key (there is no id), in the order of the day as the server sends them.
type Holiday = { day: string; name: string };

const COLUMNS: TableColumn[] = [
  { key: "day", label: t("settings.holidays.day") },
  { key: "name", label: t("settings.holidays.name") },
];

// Column length of holidays.name: a longer text would fail in the database without a field.
const NAME_MAX = 255;

type Texts = { day: string; name: string };
type Name = keyof Texts;

const EMPTY: Texts = { day: "", name: "" };
const FIELDS: readonly string[] = ["day", "name"];

// The POST body {day, name}; an empty field is not sent and comes back as a 422 "missing" at its field.
function bodyOf(texts: Texts): Record<string, string> {
  const body: Record<string, string> = {};
  const name = texts.name.trim();
  if (texts.day !== "") body.day = texts.day;
  if (name !== "") body.name = name;
  return body;
}

// A new holiday is a new row: holidays are not edited or removed from the cockpit, as in the API.
function HolidayForm({ onAdded }: { onAdded: () => void }) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [texts, setTexts] = useState<Texts>(EMPTY);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  const [added, setAdded] = useState(false);
  useFocusFirstInvalid(formRef, failure);

  function setText(name: Name, value: string) {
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
      await apiFetch("/holidays", { method: "POST", json: bodyOf(texts) });
      setTexts(EMPTY);
      setAdded(true);
      onAdded();
    } catch (caught) {
      const failed = failureOf(caught, (path) => FIELDS.includes(path));
      // The day is the key: a day that already is a holiday comes back as a 409 conflict and is said at the day field.
      setFailure(takenAt(failed, "day", t("settings.holidays.taken")));
    } finally {
      setSending(false);
    }
  }

  return (
    <form
      ref={formRef}
      noValidate
      aria-label={t("settings.holidays.new")}
      onSubmit={submit}
      className="flex flex-col gap-3"
    >
      {failure.form !== null && <ErrorLine error={failure.form} />}
      <p className="text-sm text-text-secondary">{t("settings.holidays.hint")}</p>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <FormField id={`${id}-day`} label={t("settings.holidays.day")} error={failure.fields.day}>
          {(aria) => (
            <TextInput
              {...aria}
              type="date"
              required
              value={texts.day}
              onChange={(event) => setText("day", event.target.value)}
            />
          )}
        </FormField>
        <FormField id={`${id}-name`} label={t("settings.holidays.name")} error={failure.fields.name}>
          {(aria) => (
            <TextInput
              {...aria}
              required
              maxLength={NAME_MAX}
              value={texts.name}
              onChange={(event) => setText("name", event.target.value)}
            />
          )}
        </FormField>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" disabled={sending}>
          {sending ? t("settings.adding") : t("settings.holidays.add")}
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

// Holidays of the shop: the days off of every section, in the order of the day, next to the form of a new holiday.
export function HolidaysTab() {
  const holidays = useApi<Holiday[]>("/holidays");
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <Block
        title={t("settings.holidays.title")}
        state={holidays}
        empty={(data) => data.length === 0}
        emptyText={t("settings.holidays.empty")}
      >
        {(data) => (
          <Table
            caption={t("settings.holidays.title")}
            columns={COLUMNS}
            rows={data.map((item) => ({
              day: <span className="tabular-nums">{dayText(item.day)}</span>,
              name: item.name,
            }))}
          />
        )}
      </Block>
      <BlockFrame title={t("settings.holidays.new")}>
        <HolidayForm onAdded={holidays.reload} />
      </BlockFrame>
    </div>
  );
}
