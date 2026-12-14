import { Button } from "@desops/ui-kit/components/button";
import { CircleAlert } from "lucide-react";
import { type FormEvent, useId, useRef, useState } from "react";

import { apiFetch } from "../api/client";
import { ConfirmDialog } from "../components/confirm-dialog";
import { asApiError } from "../components/field-error";
import { FormField } from "../components/form-field";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { uploadProject } from "./api";
import { uploadErrorText } from "./labels";
import type { IntakeView } from "./types";

// What the consent to replace repeats: with the revision of the open intake, or plain when none is open any more.
type Replace = { revision: number } | undefined;

// A PDF of the project goes to the server and becomes an intake. Over an open intake the person is asked first: the
// request is repeated only after the consent, with the revision of the intake read again just now.
export function ProjectUpload({ inquiryId, onDone, onSendingChange }: {
  inquiryId: string;
  onDone: (intakeId: string) => void;
  onSendingChange?: (sending: boolean) => void;
}) {
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const [sending, setSending] = useState(false);
  const pending = useRef(false);
  const [error, setError] = useState<unknown>(null);
  const [asking, setAsking] = useState<{ replace: Replace } | null>(null);

  async function send(replace: Replace): Promise<boolean> {
    if (file === null || pending.current) return false;
    pending.current = true;
    setSending(true);
    setError(null);
    onSendingChange?.(true);
    try {
      const created = await uploadProject(inquiryId, file, replace);
      onDone(created.intake_id);
      return true;
    } catch (caught) {
      const failed = asApiError(caught);
      if (failed.code === "intake_open" && replace === undefined) await ask();
      else setError(failed);
      return false;
    } finally {
      pending.current = false;
      setSending(false);
      onSendingChange?.(false);
    }
  }

  async function ask() {
    try {
      const view = await apiFetch<IntakeView>(`/inquiries/${encodeURIComponent(inquiryId)}/intake`);
      setAsking({ replace: view.status === "open" ? { revision: view.revision } : undefined });
    } catch (caught) {
      setError(asApiError(caught));
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await send(undefined);
  }

  async function replace() {
    if (asking === null) return;
    const { replace: target } = asking;
    setAsking(null);
    await send(target);
  }

  const failure = error === null ? null : uploadErrorText(error);
  return (
    <form noValidate onSubmit={submit} className="flex flex-col gap-3">
      {failure !== null && (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-text-primary">
          <CircleAlert aria-hidden="true" className="size-4 shrink-0 text-status-critical" />
          <span>{failure}</span>
        </div>
      )}
      <FormField id={`${id}-file`} label={t("intake.upload.file")} error={undefined}>
        {(aria) => (
          <TextInput
            {...aria}
            type="file"
            accept=".pdf,.stp,.step"
            disabled={sending}
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null);
              setError(null);
            }}
          />
        )}
      </FormField>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" size="sm" disabled={file === null || sending}>
          {t("intake.upload.submit")}
        </Button>
        {sending && <p role="status" className="text-sm text-text-primary">{t("intake.upload.sending")}</p>}
      </div>
      <ConfirmDialog
        open={asking !== null}
        title={t("intake.replace.title")}
        text={t("intake.replace.text")}
        confirm={t("intake.replace.confirm")}
        keep={t("intake.replace.keep")}
        sending={false}
        error={null}
        onConfirm={() => void replace()}
        onClose={() => setAsking(null)}
      />
    </form>
  );
}
