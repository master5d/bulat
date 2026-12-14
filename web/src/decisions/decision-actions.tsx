import { Button } from "@desops/ui-kit/components/button";
import { Label } from "@desops/ui-kit/components/label";
import { OctagonAlert } from "lucide-react";
import { useId, useState } from "react";

import { ApiError, apiFetch, errorText } from "../api/client";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/dialog";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";

export type DecisionStatus = "pending" | "approved" | "rejected" | "expired" | "failed";

type Kind = "approve" | "reject";

const NOTE_MAX = 500;

function asApiError(caught: unknown): ApiError {
  return caught instanceof ApiError ? caught : new ApiError(0, "unexpected_error", null);
}

// Approve takes an optional note, reject a required one (1–500 characters). A 409 means someone else decided first:
// the decision is read again and its actual status is named, then the caller reloads.
export function DecisionActions({ decision, onDone }: { decision: { id: string }; onDone: () => void }) {
  const noteId = useId();
  const [kind, setKind] = useState<Kind | null>(null);
  const [note, setNote] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [already, setAlready] = useState<string | null>(null);

  const trimmed = note.trim();
  const blocked = sending || (kind === "reject" && trimmed.length === 0);

  function open(next: Kind) {
    setKind(next);
    setNote("");
    setError(null);
  }

  function close() {
    if (!sending) setKind(null);
  }

  async function send() {
    if (kind === null || blocked) return;
    setSending(true);
    setError(null);
    const json = trimmed.length > 0 ? { note: trimmed } : {};
    try {
      await apiFetch(`/decisions/${decision.id}/${kind}`, { method: "POST", json });
      setKind(null);
      onDone();
    } catch (caught) {
      const failure = asApiError(caught);
      if (failure.status === 409) {
        await reread();
      } else {
        setError(errorText(failure));
      }
    } finally {
      setSending(false);
    }
  }

  async function reread() {
    setKind(null);
    try {
      const current = await apiFetch<{ status: DecisionStatus }>(`/decisions/${decision.id}`);
      setAlready(t("decisions.already", { status: t(`decisions.status.${current.status}`) }));
    } catch (caught) {
      setAlready(errorText(asApiError(caught)));
    }
    onDone();
  }

  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={() => open("approve")}>
          {t("decisions.approve")}
        </Button>
        <Button size="sm" variant="outline" onClick={() => open("reject")}>
          {t("decisions.reject")}
        </Button>
      </div>
      {already !== null && (
        <p role="status" className="text-sm text-text-primary">
          {already}
        </p>
      )}
      <Dialog open={kind !== null} onOpenChange={(isOpen) => (isOpen ? undefined : close())}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{kind === "reject" ? t("decisions.reject_title") : t("decisions.approve_title")}</DialogTitle>
            <DialogDescription>
              {kind === "reject" ? t("decisions.reject_hint") : t("decisions.approve_hint")}
            </DialogDescription>
          </DialogHeader>
          <form
            className="flex flex-col gap-3"
            onSubmit={(event) => {
              event.preventDefault();
              void send();
            }}
          >
            <div className="flex flex-col gap-1">
              <Label htmlFor={noteId}>{t("decisions.note")}</Label>
              <TextInput
                id={noteId}
                value={note}
                maxLength={NOTE_MAX}
                required={kind === "reject"}
                onChange={(event) => setNote(event.target.value)}
              />
            </div>
            {error !== null && (
              <p role="alert" className="flex items-center gap-2 text-sm text-text-primary">
                <OctagonAlert aria-hidden="true" className="size-4 shrink-0 text-status-critical" />
                {error}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <Button type="button" size="sm" variant="ghost" disabled={sending} onClick={close}>
                {t("decisions.cancel")}
              </Button>
              <Button type="submit" size="sm" variant={kind === "reject" ? "outline" : "default"} disabled={blocked}>
                {sending
                  ? t("decisions.sending")
                  : kind === "reject"
                    ? t("decisions.confirm_reject")
                    : t("decisions.confirm_approve")}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
