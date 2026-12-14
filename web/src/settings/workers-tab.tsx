import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";

import { apiFetch } from "../api/client";
import { type ApiState, useApi } from "../api/use-api";
import { Block, BlockFrame, ErrorLine } from "../components/block";
import { decimalText, type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { StatusBadge } from "../components/status-badge";
import { Table, type TableColumn } from "../components/table";
import { TextInput } from "../components/text-input";
import { hasKey, t } from "../i18n/t";
import { money } from "../orders/economics-block";
import { IssueBadgeButton } from "../credentials/issue-badge";
import { PinDialog } from "../credentials/pin-dialog";
import type { Section } from "./sections-tab";
import { dayText, takenAt } from "./settings-format";

// A row of GET /workers, in the order of the personnel number.
type Worker = {
  id: string;
  full_name: string;
  personnel_no: string;
  section_id: string;
  archived_at: string | null;
  has_badge?: boolean;
  has_pin?: boolean;
};

// PayScheme of the server, in its order.
const PAY_SCHEMES = ["salary", "hourly", "piece"] as const;

// A row of GET /workers/{id}/pay-rates: the newest first, as the server sends them; the cockpit does not re-sort.
type PayRate = { id: string; valid_from: string; scheme: string; amount: string };

// Column lengths of workers.full_name and .personnel_no: a longer text would fail in the database without a field.
const NAME_MAX = 255;
const NUMBER_MAX = 32;

const WORKER_COLUMNS: TableColumn[] = [
  { key: "personnel_no", label: t("settings.workers.personnel_no") },
  { key: "full_name", label: t("settings.workers.full_name") },
  { key: "section", label: t("settings.workers.section") },
  { key: "state", label: t("settings.workers.state") },
  { key: "badge", label: t("credentials.badge_status") },
  { key: "pin", label: t("credentials.pin_status") },
  { key: "rates", label: t("settings.workers.rates") },
  { key: "actions", label: "" },
];

const RATE_COLUMNS: TableColumn[] = [
  { key: "valid_from", label: t("settings.pay_rates.valid_from") },
  { key: "scheme", label: t("settings.pay_rates.scheme") },
  { key: "amount", label: t("settings.pay_rates.amount"), numeric: true },
];

function schemeText(scheme: string): string {
  const key = `pay_scheme.${scheme}`;
  return hasKey(key) ? t(key) : scheme;
}

// The section of a worker by name; until the sections are read, or for a section the list does not have, its id.
function sectionText(id: string, sections: Section[] | null): string {
  return sections?.find((section) => section.id === id)?.name ?? t("settings.workers.section_unknown", { id });
}

type WorkerTexts = { full_name: string; personnel_no: string; section_id: string };
type WorkerName = keyof WorkerTexts;

const EMPTY_WORKER: WorkerTexts = { full_name: "", personnel_no: "", section_id: "" };
const WORKER_FIELDS: readonly string[] = ["full_name", "personnel_no", "section_id"];

// The POST /workers body {full_name, personnel_no, section_id}; an empty field is not sent and comes back as a 422
// "missing" at its field.
function workerBody(texts: WorkerTexts): Record<string, string> {
  const body: Record<string, string> = {};
  const name = texts.full_name.trim();
  const number = texts.personnel_no.trim();
  if (name !== "") body.full_name = name;
  if (number !== "") body.personnel_no = number;
  if (texts.section_id !== "") body.section_id = texts.section_id;
  return body;
}

function WorkerForm({ sections, onCreated }: { sections: ApiState<Section[]>; onCreated: () => void }) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [texts, setTexts] = useState<WorkerTexts>(EMPTY_WORKER);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  const [created, setCreated] = useState<string | null>(null);
  useFocusFirstInvalid(formRef, failure);

  function setText(name: WorkerName, value: string) {
    setTexts((previous) => ({ ...previous, [name]: value }));
    setCreated(null);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    setSending(true);
    setFailure(NO_FAILURE);
    setCreated(null);
    try {
      const worker = await apiFetch<Worker>("/workers", { method: "POST", json: workerBody(texts) });
      setTexts(EMPTY_WORKER);
      setCreated(worker.full_name);
      onCreated();
    } catch (caught) {
      const failed = failureOf(caught, (path) => WORKER_FIELDS.includes(path));
      setFailure(takenAt(failed, "personnel_no", t("settings.workers.taken")));
    } finally {
      setSending(false);
    }
  }

  const field = (name: WorkerName) => ({ id: `${id}-${name}`, error: failure.fields[name] });
  const options = sections.data ?? [];
  // Until the sections are read the list is empty and says why: an error of the read, or no sections yet.
  const sectionHint =
    sections.data !== null && options.length === 0 ? t("settings.workers.no_sections") : undefined;

  return (
    <form
      ref={formRef}
      noValidate
      aria-label={t("settings.workers.new")}
      onSubmit={submit}
      className="flex flex-col gap-3"
    >
      {failure.form !== null && <ErrorLine error={failure.form} />}
      {sections.error !== null && <ErrorLine error={sections.error} onRetry={sections.reload} />}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <FormField {...field("full_name")} label={t("settings.workers.full_name_label")}>
          {(aria) => (
            <TextInput
              {...aria}
              required
              maxLength={NAME_MAX}
              value={texts.full_name}
              onChange={(event) => setText("full_name", event.target.value)}
            />
          )}
        </FormField>
        <FormField {...field("personnel_no")} label={t("settings.workers.personnel_no_label")}>
          {(aria) => (
            <TextInput
              {...aria}
              required
              maxLength={NUMBER_MAX}
              value={texts.personnel_no}
              onChange={(event) => setText("personnel_no", event.target.value)}
            />
          )}
        </FormField>
        <FormField {...field("section_id")} label={t("settings.workers.section")} hint={sectionHint}>
          {(aria) => (
            <Select
              {...aria}
              required
              value={texts.section_id}
              onChange={(event) => setText("section_id", event.target.value)}
            >
              <option value="">{t("settings.choose")}</option>
              {options.map((section) => (
                <option key={section.id} value={section.id}>
                  {section.name}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" disabled={sending}>
          {sending ? t("settings.adding") : t("settings.workers.create")}
        </Button>
        {created !== null && (
          <p role="status" className="text-sm text-text-primary">
            {t("settings.workers.created", { name: created })}
          </p>
        )}
      </div>
    </form>
  );
}

type RateTexts = { valid_from: string; scheme: string; amount: string };
type RateName = keyof RateTexts;

const EMPTY_RATE: RateTexts = { valid_from: "", scheme: "", amount: "" };
const RATE_FIELDS: readonly string[] = ["valid_from", "scheme", "amount"];

// The POST body {valid_from, scheme, amount}: the amount goes as a string ("350.00"), never through Number; an empty
// field is not sent and comes back as a 422 "missing" at its field.
function rateBody(texts: RateTexts): Record<string, string> {
  const body: Record<string, string> = {};
  const amount = decimalText(texts.amount);
  if (texts.valid_from !== "") body.valid_from = texts.valid_from;
  if (texts.scheme !== "") body.scheme = texts.scheme;
  if (amount !== "") body.amount = amount;
  return body;
}

// A new pay rate of the worker is a new row from its day: the history is not edited after the fact, as in the API.
function PayRateForm({ workerId, onAdded }: { workerId: string; onAdded: () => void }) {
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
      await apiFetch(`/workers/${workerId}/pay-rates`, { method: "POST", json: rateBody(texts) });
      setTexts(EMPTY_RATE);
      setAdded(true);
      onAdded();
    } catch (caught) {
      const failed = failureOf(caught, (path) => RATE_FIELDS.includes(path));
      setFailure(takenAt(failed, "valid_from", t("settings.pay_rates.taken")));
    } finally {
      setSending(false);
    }
  }

  const field = (name: RateName) => ({ id: `${id}-${name}`, error: failure.fields[name] });

  return (
    <form
      ref={formRef}
      noValidate
      aria-label={t("settings.pay_rates.new")}
      onSubmit={submit}
      className="flex flex-col gap-3"
    >
      {failure.form !== null && <ErrorLine error={failure.form} />}
      <p className="text-sm text-text-secondary">{t("settings.history_hint")}</p>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <FormField {...field("valid_from")} label={t("settings.pay_rates.valid_from")}>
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
        <FormField {...field("scheme")} label={t("settings.pay_rates.scheme")}>
          {(aria) => (
            <Select {...aria} required value={texts.scheme} onChange={(event) => setText("scheme", event.target.value)}>
              <option value="">{t("settings.choose")}</option>
              {PAY_SCHEMES.map((scheme) => (
                <option key={scheme} value={scheme}>
                  {t(`pay_scheme.${scheme}`)}
                </option>
              ))}
            </Select>
          )}
        </FormField>
        <FormField {...field("amount")} label={t("settings.pay_rates.amount")} hint={t("settings.pay_rates.amount_hint")}>
          {(aria) => (
            <TextInput
              {...aria}
              required
              inputMode="decimal"
              value={texts.amount}
              onChange={(event) => setText("amount", event.target.value)}
            />
          )}
        </FormField>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" disabled={sending}>
          {sending ? t("settings.adding") : t("settings.pay_rates.add")}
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

// The pay rates of one worker: the history as the server sends it (the newest first) next to the form of a new rate.
function PayRates({ worker }: { worker: Worker }) {
  const rates = useApi<PayRate[]>(`/workers/${worker.id}/pay-rates`);
  const title = t("settings.pay_rates.title_of", { name: worker.full_name });
  return (
    <section aria-label={title} className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <Block title={title} state={rates} empty={(data) => data.length === 0} emptyText={t("settings.pay_rates.empty")}>
        {(data) => (
          <Table
            caption={title}
            columns={RATE_COLUMNS}
            rows={data.map((rate) => ({
              valid_from: <span className="tabular-nums">{dayText(rate.valid_from)}</span>,
              scheme: schemeText(rate.scheme),
              amount: money(rate.amount),
            }))}
          />
        )}
      </Block>
      <BlockFrame title={t("settings.pay_rates.new")}>
        <PayRateForm workerId={worker.id} onAdded={rates.reload} />
      </BlockFrame>
    </section>
  );
}

// Workers of the shop: the list, the pay rates of the chosen worker and the form of a new worker. The sections are read
// for their names and for the choice of a section in the form.
export function WorkersTab() {
  const workers = useApi<Worker[]>("/workers");
  const sections = useApi<Section[]>("/sections");
  const [chosen, setChosen] = useState<string | null>(null);
  const [pinWorker, setPinWorker] = useState<Worker | null>(null);
  const worker = workers.data?.find((item) => item.id === chosen) ?? null;
  return (
    <div className="flex flex-col gap-4">
      <Block
        title={t("settings.workers.title")}
        state={workers}
        empty={(data) => data.length === 0}
        emptyText={t("settings.workers.empty")}
      >
        {(data) => (
          <Table
            caption={t("settings.workers.title")}
            columns={WORKER_COLUMNS}
            rows={data.map((item) => ({
              personnel_no: <span className="font-mono">{item.personnel_no}</span>,
              full_name: item.full_name,
              section: sectionText(item.section_id, sections.data),
              state:
                item.archived_at === null ? (
                  <StatusBadge tone="good" label={t("settings.workers.active")} />
                ) : (
                  <StatusBadge tone="neutral" label={t("settings.workers.archived")} />
                ),
              badge: item.has_badge ? t("credentials.status_yes") : t("credentials.status_no"),
              pin: item.has_pin ? t("credentials.status_yes") : t("credentials.status_no"),
              rates: (
                <Button
                  type="button"
                  size="sm"
                  variant={item.id === chosen ? "secondary" : "outline"}
                  aria-pressed={item.id === chosen}
                  aria-label={t("settings.workers.rates_for", { name: item.full_name })}
                  onClick={() => setChosen(item.id)}
                >
                  {t("settings.workers.show_rates")}
                </Button>
              ),
              actions:
                item.archived_at === null ? (
                  <div className="flex items-center gap-2">
                    <IssueBadgeButton worker={item} onIssued={workers.reload} />
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => setPinWorker(item)}
                    >
                      {t("credentials.set_pin")}
                    </Button>
                  </div>
                ) : null,
            }))}
          />
        )}
      </Block>
      {worker === null ? (
        <BlockFrame title={t("settings.pay_rates.title")}>
          <p className="text-sm text-text-secondary">{t("settings.pay_rates.choose")}</p>
        </BlockFrame>
      ) : (
        <PayRates key={worker.id} worker={worker} />
      )}
      <BlockFrame title={t("settings.workers.new")}>
        <WorkerForm sections={sections} onCreated={workers.reload} />
      </BlockFrame>
      <PinDialog
        worker={pinWorker}
        open={pinWorker !== null}
        onClose={() => setPinWorker(null)}
        onDone={() => {
          setPinWorker(null);
          workers.reload();
        }}
      />
    </div>
  );
}
