import { Alert } from "@desops/ui-kit/components/alert";
import { Button } from "@desops/ui-kit/components/button";
import { useState } from "react";
import { useNavigate } from "react-router";

import { ApiError, apiRequest } from "../api/client";
import { useDemoMode } from "../app/demo-mode";
import { useAuth } from "../auth/auth-context";
import { getToken } from "../auth/session";
import { DangerButton } from "../components/danger-button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/dialog";
import { t } from "../i18n/t";

type ResetErrorKey = "demo.reset_failed" | "demo.reset_unknown";

async function resetErrorMessage(error: unknown, token: string | null): Promise<ResetErrorKey | null> {
  if (!(error instanceof ApiError) || error.status !== 0) return "demo.reset_failed";
  try {
    await apiRequest("/auth/me", {}, { token, onUnauthorized: () => {} });
  } catch (probeError) {
    if (probeError instanceof ApiError && probeError.status === 401) return null;
    if (probeError instanceof ApiError && probeError.status === 0) return "demo.reset_unknown";
  }
  return "demo.reset_failed";
}

export function DemoReset() {
  const demo = useDemoMode();
  const { me, logout } = useAuth();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [sending, setSending] = useState(false);
  const [errorKey, setErrorKey] = useState<ResetErrorKey | null>(null);

  if (!demo || me?.role !== "owner") return null;

  function openConfirmation() {
    setErrorKey(null);
    setOpen(true);
  }

  function closeConfirmation() {
    if (!sending) setOpen(false);
  }

  async function reset() {
    if (sending) return;
    setSending(true);
    setErrorKey(null);
    const token = getToken();
    try {
      // The reset returns an empty 202. A refusal belongs in the dialog, including a 401.
      await apiRequest<Blob>("/demo/reset", { method: "POST", responseType: "blob" }, {
        token,
        onUnauthorized: () => {},
      });
    } catch (error) {
      const message = await resetErrorMessage(error, token);
      if (message) {
        setErrorKey(message);
        setSending(false);
        return;
      }
    }
    await logout();
    navigate("/login", { replace: true });
  }

  return (
    <div>
      <DangerButton type="button" size="sm" onClick={openConfirmation}>
        {t("demo.reset")}
      </DangerButton>
      <Dialog open={open} onOpenChange={(next) => { if (!next) closeConfirmation(); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("demo.reset")}</DialogTitle>
            <DialogDescription>{t("demo.reset_confirm")}</DialogDescription>
          </DialogHeader>
          {errorKey && <Alert variant="error">{t(errorKey)}</Alert>}
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" size="sm" variant="ghost" onClick={closeConfirmation} disabled={sending}>
              {t("demo.reset_cancel")}
            </Button>
            <DangerButton type="button" size="sm" onClick={reset} disabled={sending}>
              {t(sending ? "common.sending" : "demo.reset")}
            </DangerButton>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
