import { Button } from "@desops/ui-kit/components/button";
import { Card } from "@desops/ui-kit/components/card";
import { CircleAlert } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { ApiError, errorText } from "../api/client";
import { useApi } from "../api/use-api";
import { ErrorLine } from "../components/block";
import { ConfirmDialog } from "../components/confirm-dialog";
import { asApiError } from "../components/field-error";
import { StatusBadge } from "../components/status-badge";
import { t } from "../i18n/t";
import { editable } from "../inquiries/format";
import type { InquiryCard } from "../inquiries/types";
import { acceptIntake, cancelIntake, projectFileUrl, sendIntakeOps, useIntake } from "./api";
import { IntakeSummary } from "./intake-summary";
import { FlagMark, IntakeTable } from "./intake-table";
import { editErrorText, toneOf } from "./labels";
import type { ApplyResult, IntakeEditView, IntakeOp, IntakeView } from "./types";

type Step = "accept" | "cancel";

// A 409 that says the page no longer matches the server: the view changed, the intake or the inquiry is closed.
const STALE_CODES = new Set(["intake_stale", "inquiry_stale", "intake_not_open", "inquiry_not_draft", "inquiry_closed"]);

function isStale(error: ApiError): boolean {
  return error.status === 409 && STALE_CODES.has(error.code);
}

function staleText(error: ApiError): string {
  return error.code === "intake_stale" || error.code === "inquiry_stale" ? t("intake.stale.text") : errorText(error);
}

export function IntakePage() {
  const { inquiryId = "" } = useParams();
  return <IntakeDetails key={inquiryId} inquiryId={inquiryId} />;
}

function BackLink({ inquiryId }: { inquiryId: string }) {
  return (
    <Link to={`/inquiries/${encodeURIComponent(inquiryId)}`} className="text-dense text-primary underline underline-offset-2">
      {t("intake.page.back")}
    </Link>
  );
}

function IntakeDetails({ inquiryId }: { inquiryId: string }) {
  const navigate = useNavigate();
  const card = useApi<InquiryCard>(`/inquiries/${encodeURIComponent(inquiryId)}`);
  const intake = useIntake(inquiryId);
  const [step, setStep] = useState<Step | null>(null);
  const [sending, setSending] = useState(false);
  // The words of the page-level block that says the page no longer matches the server; null while it does.
  const [stale, setStale] = useState<string | null>(null);
  // Set from the click on the refresh until both reads have answered: what was on the page stays until then.
  const [reloading, setReloading] = useState<{ intake: IntakeView | null; card: InquiryCard | null } | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  // The answer to the last edit stands in for the read until the next reload.
  const [edited, setEdited] = useState<IntakeEditView | null>(null);

  // The stale block has the one way out; the focus goes there once the dialog that was open has left.
  const reloadButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (stale !== null && step === null) reloadButton.current?.focus();
  }, [stale, step]);

  const pending = intake.loading || card.loading;
  useEffect(() => {
    if (reloading === null || pending) return;
    if (intake.data !== reloading.intake || card.data !== reloading.card || intake.error !== null || card.error !== null) {
      setReloading(null);
      setStale(null);
      setEdited(null);
    }
  }, [reloading, pending, intake.data, intake.error, card.data, card.error]);

  const error = intake.error ?? card.error;
  if (error !== null && (intake.data === null || card.data === null)) {
    return <ErrorLine error={error} onRetry={() => { intake.reload(); card.reload(); }} />;
  }
  if (intake.loading && intake.data === null || card.loading && card.data === null) {
    return <p role="status" className="text-sm text-text-secondary">{t("block.loading")}</p>;
  }
  if (card.data === null) return null;
  if (intake.data === null) {
    return (
      <div className="space-y-2">
        <p className="text-sm text-text-primary">{t("intake.page.missing")}</p>
        <BackLink inquiryId={inquiryId} />
      </div>
    );
  }

  const view: IntakeView = edited ?? intake.data;
  const inquiry = card.data;
  const open = view.status === "open";
  const canWrite = editable(inquiry) && open;
  const refreshing = pending || reloading !== null;
  const locked = stale !== null || refreshing;

  function refresh() {
    setFailure(null);
    setReloading({ intake: intake.data, card: card.data });
    intake.reload();
    card.reload();
  }

  // The one way an edit leaves the page: the current revision goes, the answer replaces the view. The words of a
  // refusal go back to whoever edited; a stale answer is the page's own block and the forms keep what was typed.
  async function apply(ops: IntakeOp[]): Promise<ApplyResult> {
    setSending(true);
    setFailure(null);
    try {
      const next = await sendIntakeOps(inquiryId, view.revision, ops);
      setEdited(next);
      return { ok: true, view: next };
    } catch (caught) {
      const failed = asApiError(caught);
      if (isStale(failed)) {
        setStale(staleText(failed));
        return { ok: false, message: null };
      }
      return { ok: false, message: editErrorText(failed) ?? errorText(failed) };
    } finally {
      setSending(false);
    }
  }

  async function run(action: Step) {
    setSending(true);
    setFailure(null);
    try {
      if (action === "accept") {
        await acceptIntake(inquiryId, view.revision, inquiry.inquiry.revision);
        navigate(`/inquiries/${encodeURIComponent(inquiryId)}`);
        return;
      }
      await cancelIntake(inquiryId, view.revision);
      setEdited(null);
      intake.reload();
    } catch (caught) {
      const failed = asApiError(caught);
      if (isStale(failed)) setStale(staleText(failed));
      else setFailure(editErrorText(failed) ?? errorText(failed));
    } finally {
      setSending(false);
      setStep(null);
    }
  }

  // A table flag stands in its own table's heading; the list at the top keeps only the page and the intake.
  const pageFlags = view.flags.filter((flag) => flag.row === null && flag.table === null);
  const rowFlags = view.flags.filter((flag) => flag.row !== null);
  return (
    <div className="space-y-4">
      <Card className="gap-3 p-4">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <BackLink inquiryId={inquiryId} />
          <h1 className="text-lg font-semibold text-text-primary">
            <a
              href={projectFileUrl(inquiryId, view.file.id)}
              target="_blank"
              rel="noopener noreferrer"
              className="break-all text-primary underline underline-offset-2"
            >
              {view.file.name}
            </a>
          </h1>
          <span aria-label={t("intake.page.status")}>
            <StatusBadge tone={toneOf(view.status, view.summary.blocking)} label={t(`intake.status.${view.status}`)} />
          </span>
        </div>
        <IntakeSummary summary={view.summary} />
        {!canWrite && <p className="text-dense text-text-secondary">{t("intake.page.read_only")}</p>}
      </Card>

      {stale !== null && (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-text-primary">
          <CircleAlert aria-hidden="true" className="size-4 shrink-0 text-status-critical" />
          <span>{stale}</span>
          <Button ref={reloadButton} type="button" size="sm" variant="outline" disabled={refreshing} onClick={refresh}>
            {t("intake.stale.reload")}
          </Button>
        </div>
      )}
      {failure !== null && (
        <div role="alert" className="flex items-center gap-2 text-sm text-text-primary">
          <CircleAlert aria-hidden="true" className="size-4 shrink-0 text-status-critical" />
          <span>{failure}</span>
        </div>
      )}

      {pageFlags.length > 0 && (
        <Card className="gap-2 p-4">
          <h2 className="text-sm font-semibold text-text-primary">{t("intake.flags.title")}</h2>
          <ul aria-label={t("intake.flags.title")} className="space-y-1">
            {pageFlags.map((flag, index) => (
              <li key={index} className="flex flex-wrap items-center gap-x-3">
                <FlagMark flag={flag} />
                {flag.page !== null && (
                  <span className="text-dense text-text-secondary">
                    <span className="font-mono tabular-nums">{t("intake.flags.page", { page: flag.page })}</span>
                  </span>
                )}
              </li>
            ))}
          </ul>
        </Card>
      )}

      {view.tables.map((table) => (
        <Card key={table.id} className="p-4">
          <IntakeTable
            table={table}
            flags={rowFlags.filter((flag) => flag.table === table.id)}
            tableFlags={view.flags.filter((flag) => flag.row === null && flag.table === table.id)}
            editable={canWrite}
            inquiryId={inquiryId}
            fileId={view.file.id}
            apply={apply}
            busy={sending || locked}
          />
        </Card>
      ))}

      {canWrite && (
        <div className="flex flex-wrap gap-2">
          <Button type="button" size="sm" disabled={!view.can_accept || locked || sending} onClick={() => setStep("accept")}>
            {t("intake.accept.open")}
          </Button>
          <Button type="button" size="sm" variant="outline" disabled={locked || sending} onClick={() => setStep("cancel")}>
            {t("intake.cancel.open")}
          </Button>
        </div>
      )}

      <ConfirmDialog
        open={step === "accept"}
        title={t("intake.accept.title")}
        text={t(view.tables.some((table) => table.kind === "elements" && !table.excluded) ? "intake.accept.text_elements" : "intake.accept.text")}
        confirm={t("intake.accept.confirm")}
        keep={t("intake.accept.keep")}
        sending={sending}
        error={null}
        onConfirm={() => void run("accept")}
        onClose={() => setStep(null)}
      />
      <ConfirmDialog
        open={step === "cancel"}
        title={t("intake.cancel.title")}
        text={t("intake.cancel.text")}
        confirm={t("intake.cancel.confirm")}
        keep={t("intake.cancel.keep")}
        danger
        sending={sending}
        error={null}
        onConfirm={() => void run("cancel")}
        onClose={() => setStep(null)}
      />
    </div>
  );
}
