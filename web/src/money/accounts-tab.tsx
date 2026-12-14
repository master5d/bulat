import { Button } from "@desops/ui-kit/components/button";
import { CircleAlert } from "lucide-react";
import { type FormEvent, useId, useState } from "react";

import { ApiError, apiFetch, errorText } from "../api/client";
import { useApi } from "../api/use-api";
import { useAuth } from "../auth/auth-context";
import { isOffice } from "../auth/roles";
import { Block, BlockFrame } from "../components/block";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/dialog";
import { asApiError } from "../components/field-error";
import { FormField } from "../components/form-field";
import { StatusBadge } from "../components/status-badge";
import { Table, type TableColumn } from "../components/table";
import { TextInput } from "../components/text-input";
import { hasKey, t } from "../i18n/t";
import { formatDate } from "../lib/format";
import { feedTime } from "../orders/feed-block";
import { type AllocationReport, periodText, type Statement, StatementReport } from "./statement-report";

// A row of GET /accounts, sorted by name on the server. A bank account always has a number; cash has none.
export type Account = {
  id: string;
  name: string;
  kind: "bank" | "cash";
  legal_entity_id: string | null;
  number: string | null;
  bank_code: string | null;
  opened_on: string | null;
  closed_on: string | null;
};

// Result of POST /statements/client-bank per account.
export type ClientBankResult = {
  account_id: string;
  statement: Statement;
  created: number;
  duplicates: number;
  report: AllocationReport;
};

const ACCOUNT_COLUMNS: TableColumn[] = [
  { key: "name", label: t("money.accounts.name") },
  { key: "kind", label: t("money.accounts.kind") },
  { key: "number", label: t("money.accounts.number") },
  { key: "opened_on", label: t("money.accounts.opened_on") },
  { key: "state", label: t("money.accounts.state") },
  { key: "statements", label: t("money.accounts.statements") },
];

const STATEMENT_COLUMNS: TableColumn[] = [
  { key: "period", label: t("money.statements.period") },
  { key: "source", label: t("money.statements.source") },
  { key: "loaded", label: t("money.statements.loaded") },
  { key: "report", label: t("money.statements.report") },
];

function uploadErrorText(error: ApiError): string {
  if (error.code === "unknown_account") {
    const detail = error.detail as { numbers?: string[] | string } | null;
    let numbers = "";
    if (Array.isArray(detail?.numbers)) {
      numbers = detail.numbers.join(", ");
    } else if (typeof detail?.numbers === "string") {
      numbers = detail.numbers;
    }
    return t("errors.unknown_account", { numbers });
  }
  const key = `errors.${error.code}`;
  return hasKey(key) ? t(key) : errorText(error);
}

function UploadStatementDialog({
  open,
  onClose,
  onUploaded,
  accounts,
}: {
  open: boolean;
  onClose: () => void;
  onUploaded: () => void;
  accounts: Account[];
}) {
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [results, setResults] = useState<ClientBankResult[] | null>(null);

  function close() {
    setFile(null);
    setError(null);
    setResults(null);
    onClose();
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (file === null || sending) return;
    setSending(true);
    setError(null);
    const body = new FormData();
    body.append("file", file);
    try {
      const data = await apiFetch<ClientBankResult[]>("/statements/client-bank", {
        method: "POST",
        body,
      });
      setResults(data);
      onUploaded();
    } catch (caught) {
      setError(asApiError(caught));
    } finally {
      setSending(false);
    }
  }

  function accountName(accountId: string): string {
    const found = accounts.find((a) => a.id === accountId);
    if (!found) return accountId;
    return found.number ? `${found.name} (${found.number})` : found.name;
  }

  return (
    <Dialog open={open} onOpenChange={(next) => (next || sending ? undefined : close())}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{t("money.upload.title")}</DialogTitle>
          <DialogDescription>{t("money.upload.hint")}</DialogDescription>
        </DialogHeader>

        {results === null ? (
          <form noValidate onSubmit={submit} className="flex flex-col gap-4">
            {error !== null && (
              <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-text-primary">
                <CircleAlert aria-hidden="true" className="size-4 shrink-0 text-status-critical" />
                <span>{uploadErrorText(error)}</span>
              </div>
            )}
            <FormField id={`${id}-file`} label={t("money.upload.file")} error={undefined}>
              {(aria) => (
                <TextInput
                  {...aria}
                  type="file"
                  accept=".txt"
                  onChange={(event) => {
                    setFile(event.target.files?.[0] ?? null);
                    setError(null);
                  }}
                />
              )}
            </FormField>
            <div className="flex justify-end gap-2">
              <Button type="button" size="sm" variant="ghost" disabled={sending} onClick={close}>
                {t("money.upload.cancel")}
              </Button>
              <Button type="submit" size="sm" disabled={file === null || sending}>
                {sending ? t("money.upload.sending") : t("money.upload.submit")}
              </Button>
            </div>
          </form>
        ) : (
          <div className="flex flex-col gap-6">
            <div className="flex flex-col gap-6">
              {results.map((item) => (
                <div key={item.account_id} className="flex flex-col gap-3 rounded border border-surface-variant p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-base font-semibold text-text-primary">
                      {accountName(item.account_id)}
                    </h3>
                    <span className="text-sm text-text-secondary">
                      {t("money.upload.duplicates", { count: item.duplicates })}
                    </span>
                  </div>
                  <StatementReport statement={item.statement} report={item.report} />
                </div>
              ))}
            </div>
            <div className="flex justify-end">
              <Button type="button" size="sm" onClick={close}>
                {t("money.upload.close")}
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

// The state is a word with an icon: an open account is good, a closed one is neutral and names its day.
function AccountState({ account }: { account: Account }) {
  if (account.closed_on === null) return <StatusBadge tone="good" label={t("money.accounts.open")} />;
  return <StatusBadge tone="neutral" label={t("money.accounts.closed", { date: formatDate(account.closed_on) })} />;
}

// The statements of one account, the newest first, and under them the report of the chosen statement. The report is
// its own block next to the table, not a card inside the card.
function StatementsSection({ account }: { account: Account }) {
  const statements = useApi<Statement[]>(`/accounts/${account.id}/statements`);
  const [chosen, setChosen] = useState<string | null>(null);
  const title = t("money.statements.title_of", { name: account.name });
  const statement = statements.data?.find((item) => item.id === chosen) ?? null;
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-4">
      <Block
        title={title}
        state={statements}
        empty={(data) => data.length === 0}
        emptyText={t("money.statements.empty")}
      >
        {(data) => (
          <Table
            caption={title}
            columns={STATEMENT_COLUMNS}
            rows={data.map((item) => {
              const period = periodText(item);
              return {
                period: <span className="tabular-nums">{period}</span>,
                source:
                  item.source_doc === null ? (
                    <span className="text-text-secondary">{t("money.statements.no_source")}</span>
                  ) : (
                    <span className="font-mono">{item.source_doc}</span>
                  ),
                loaded: <span className="tabular-nums">{feedTime(item.created_at)}</span>,
                report: (
                  <Button
                    type="button"
                    size="sm"
                    variant={item.id === chosen ? "secondary" : "outline"}
                    aria-pressed={item.id === chosen}
                    aria-label={t("money.statements.show_for", { period })}
                    onClick={() => setChosen(item.id)}
                  >
                    {t("money.statements.show")}
                  </Button>
                ),
              };
            })}
          />
        )}
      </Block>
      {statement !== null && <StatementReport statement={statement} />}
    </section>
  );
}

// Accounts and statements: the accounts of the shop, the statements of the chosen account and the allocation report of
// a statement. A statement is loaded only for the account the user opens.
export function AccountsTab() {
  const { me } = useAuth();
  const accounts = useApi<Account[]>("/accounts");
  const [chosen, setChosen] = useState<string | null>(null);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);

  const account = accounts.data?.find((item) => item.id === chosen) ?? null;
  const canUpload = isOffice(me?.role);

  function handleUploaded() {
    accounts.reload();
    setReloadToken((v) => v + 1);
  }

  return (
    <div className="flex flex-col gap-4">
      {canUpload && (
        <div className="flex flex-wrap items-center gap-3">
          <Button type="button" size="sm" onClick={() => setUploadOpen(true)}>
            {t("money.upload.button")}
          </Button>
        </div>
      )}
      <Block
        title={t("money.accounts.title")}
        state={accounts}
        empty={(data) => data.length === 0}
        emptyText={t("money.accounts.empty")}
      >
        {(data) => (
          <Table
            caption={t("money.accounts.title")}
            columns={ACCOUNT_COLUMNS}
            rows={data.map((item) => ({
              name: item.name,
              kind: t(`money.account_kind.${item.kind}`),
              number:
                item.number === null ? (
                  <span className="text-text-secondary">{t("money.accounts.no_number")}</span>
                ) : (
                  <span className="font-mono tabular-nums">{item.number}</span>
                ),
              opened_on:
                item.opened_on === null ? (
                  <span className="text-text-secondary">{t("money.accounts.not_set")}</span>
                ) : (
                  <span className="tabular-nums">{formatDate(item.opened_on)}</span>
                ),
              state: <AccountState account={item} />,
              statements: (
                <Button
                  type="button"
                  size="sm"
                  variant={item.id === chosen ? "secondary" : "outline"}
                  aria-pressed={item.id === chosen}
                  aria-label={t("money.accounts.show_for", { name: item.name })}
                  onClick={() => setChosen(item.id)}
                >
                  {t("money.accounts.show")}
                </Button>
              ),
            }))}
          />
        )}
      </Block>
      {account === null ? (
        <BlockFrame title={t("money.statements.title")}>
          <p className="text-sm text-text-secondary">{t("money.statements.choose")}</p>
        </BlockFrame>
      ) : (
        <StatementsSection key={`${account.id}-${reloadToken}`} account={account} />
      )}
      {uploadOpen && (
        <UploadStatementDialog
          open={uploadOpen}
          onClose={() => setUploadOpen(false)}
          onUploaded={handleUploaded}
          accounts={accounts.data ?? []}
        />
      )}
    </div>
  );
}
