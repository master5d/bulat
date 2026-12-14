import { useId, useState } from "react";

import { useApi } from "../api/use-api";
import { useShopDate } from "../app/shop-date";
import { Block, BlockFrame, ErrorLine } from "../components/block";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { Table, type TableColumn } from "../components/table";
import { t } from "../i18n/t";
import { minutes } from "../inquiries/format";
import type { QuoteOperation } from "../inquiries/types";
import { dayText } from "./settings-format";
import {
  effectiveOn, newestFirst, QuoteChangeHint, quoteDecimal, QuoteInput, quoteMoney, QuoteReferenceForm, quoteText,
} from "./tariffs-tab";

const OPERATIONS = "/settings/operations";
const MODES = ["per_piece", "per_load"] as const satisfies readonly QuoteOperation["mode"][];
const COLUMNS: TableColumn[] = [
  { key: "operation", label: t("settings.quote_operations.operation") },
  { key: "price", label: t("settings.quote_operations.hour_price"), numeric: true },
  { key: "minutes", label: t("settings.quote_operations.default_minutes"), numeric: true },
  { key: "history", label: t("settings.quote_operations.history") },
];

function RateHistory({ rates }: { rates: QuoteOperation["rates"] }) {
  if (rates.length === 0) return <span className="text-text-secondary">{t("settings.quote_operations.no_history")}</span>;
  return (
    <details className="py-1">
      <summary className="cursor-pointer">{t("settings.quote_operations.history")}</summary>
      <ul className="space-y-1 pt-1">
        {rates.map((rate) => (
          <li key={rate.id} className="font-mono tabular-nums">
            {t("settings.quote_operations.rate_line", {
              date: dayText(rate.valid_from),
              price: quoteMoney(rate.hour_price),
              minutes: minutes(rate.default_minutes),
            })}
          </li>
        ))}
      </ul>
    </details>
  );
}

function OperationTable({ operations, on }: { operations: QuoteOperation[]; on: string | null }) {
  return (
    <Table
      caption={t("settings.tab.quote-operations")}
      columns={COLUMNS}
      rows={operations.map((operation) => {
        const rates = newestFirst(operation.rates);
        const rate = effectiveOn(rates, on);
        return {
          operation: (
            <>
              <div>{operation.name}</div>
              <div className="text-text-secondary">{t(`settings.quote_operations.mode.${operation.mode}`)}</div>
            </>
          ),
          price: rate === undefined
            ? <span className="font-sans text-text-secondary">{on === null ? "—" : t("settings.quote.no_rate")}</span>
            : quoteMoney(rate.hour_price),
          minutes: rate === undefined ? "—" : minutes(rate.default_minutes),
          history: <RateHistory rates={rates} />,
        };
      })}
    />
  );
}

function OperationForm({ reload }: { reload: () => void }) {
  const title = t("settings.quote_operations.new_operation");
  const modeId = useId();
  return (
    <BlockFrame title={title}>
      <QuoteReferenceForm
        label={title}
        button={t("settings.quote_operations.add_operation")}
        fields={["name", "mode"]}
        request={(data, errors) => ({
          path: OPERATIONS,
          json: { name: quoteText(data, "name", errors), mode: quoteText(data, "mode", errors) },
        })}
        onSaved={reload}
      >
        {(errors) => (
          <div className="grid gap-3 sm:grid-cols-2">
            <QuoteInput
              name="name" label={t("settings.quote_operations.name")} error={errors.name} maxLength={128} required
            />
            <FormField id={modeId} label={t("settings.quote_operations.mode")} error={errors.mode}>
              {(aria) => (
                <Select {...aria} name="mode" required>
                  <option value="">{t("settings.choose")}</option>
                  {MODES.map((mode) => (
                    <option key={mode} value={mode}>{t(`settings.quote_operations.mode.${mode}`)}</option>
                  ))}
                </Select>
              )}
            </FormField>
          </div>
        )}
      </QuoteReferenceForm>
    </BlockFrame>
  );
}

function RateForm({ operations, reload }: { operations: QuoteOperation[]; reload: () => void }) {
  const title = t("settings.quote_operations.new_rate");
  const operationId = useId();
  return (
    <BlockFrame title={title}>
      <QuoteReferenceForm
        label={title}
        button={t("settings.quote_operations.add_rate")}
        fields={["valid_from", "hour_price", "default_minutes"]}
        request={(data, errors) => ({
          path: `${OPERATIONS}/${encodeURIComponent(quoteText(data, "operation_id", errors))}/rates`,
          json: {
            valid_from: quoteText(data, "valid_from", errors),
            hour_price: quoteDecimal(data, "hour_price", errors),
            default_minutes: quoteDecimal(data, "default_minutes", errors),
          },
        })}
        onSaved={reload}
      >
        {(errors) => (
          <>
            <FormField id={operationId} label={t("settings.quote_operations.operation")} error={errors.operation_id}>
              {(aria) => (
                <Select {...aria} name="operation_id" required>
                  <option value="">{t("settings.choose")}</option>
                  {operations.map((operation) => (
                    <option key={operation.id} value={operation.id}>{operation.name}</option>
                  ))}
                </Select>
              )}
            </FormField>
            <div className="grid gap-3 sm:grid-cols-3">
              <QuoteInput
                name="valid_from" label={t("settings.quote.valid_from")} error={errors.valid_from} type="date" required
              />
              <QuoteInput
                name="hour_price" label={t("settings.quote_operations.hour_price")} error={errors.hour_price}
                inputMode="decimal" required
              />
              <QuoteInput
                name="default_minutes" label={t("settings.quote_operations.default_minutes")} error={errors.default_minutes}
                inputMode="decimal" defaultValue="0" required
              />
            </div>
          </>
        )}
      </QuoteReferenceForm>
    </BlockFrame>
  );
}

export function QuoteOperationsTab() {
  const operations = useApi<QuoteOperation[]>(OPERATIONS);
  const { on } = useShopDate();
  const [lastOperations, setLastOperations] = useState<QuoteOperation[] | null>(null);
  if (operations.data !== null && operations.data !== lastOperations) {
    setLastOperations(operations.data);
  }
  const data = operations.data ?? lastOperations;
  const listState = data === null ? operations : { ...operations, data, loading: false, error: null };

  return (
    <div className="space-y-4">
      <QuoteChangeHint />
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
        <div className="space-y-2">
          {data !== null && operations.error !== null && (
            <ErrorLine error={operations.error} onRetry={operations.reload} />
          )}
          <Block
            title={t("settings.tab.quote-operations")}
            state={listState}
            empty={(rows) => rows.length === 0}
            emptyText={t("settings.quote_operations.empty")}
          >
            {(rows) => <OperationTable operations={rows} on={on} />}
          </Block>
        </div>
        <div className="space-y-4">
          <OperationForm reload={operations.reload} />
          {data !== null && data.length > 0 && <RateForm operations={data} reload={operations.reload} />}
        </div>
      </div>
    </div>
  );
}
