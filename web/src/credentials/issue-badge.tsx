import { Button } from "@desops/ui-kit/components/button";
import { useState } from "react";
import { useLocation, useNavigate } from "react-router";

import { ApiError, apiFetch } from "../api/client";
import { ConfirmDialog } from "../components/confirm-dialog";
import { t } from "../i18n/t";

export interface IssueBadgeButtonProps {
  worker: {
    id: string;
    full_name: string;
    personnel_no: string;
    section_id: string;
  };
  printPath?: string;
  onIssued?: () => void;
}

export function IssueBadgeButton({ worker, printPath, onIssued }: IssueBadgeButtonProps) {
  const [open, setOpen] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const location = useLocation();
  const navigate = useNavigate();

  const handleConfirm = async () => {
    setSending(true);
    setError(null);
    try {
      const data = await apiFetch<{ worker_id: string; badge: string; issued_at: string }>(
        `/workers/${worker.id}/badge`,
        { method: "POST" },
      );
      setOpen(false);
      onIssued?.();
      const targetPath = printPath ?? (location.pathname.startsWith("/w") ? "/w/master/badge" : "/settings/badge");
      navigate(targetPath, {
        state: {
          secret: data.badge,
          worker,
          origin: window.location.origin,
        },
      });
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err);
      } else {
        setError(new ApiError(0, "network_error", null));
      }
    } finally {
      setSending(false);
    }
  };

  return (
    <>
      <Button
        type="button"
        size="sm"
        variant="outline"
        onClick={() => {
          setError(null);
          setOpen(true);
        }}
      >
        {t("credentials.issue_badge")}
      </Button>
      <ConfirmDialog
        open={open}
        title={t("credentials.issue_badge_title")}
        text={t("credentials.issue_badge_warning")}
        confirm={t("credentials.issue_badge_confirm")}
        keep={t("credentials.issue_badge_keep")}
        danger
        sending={sending}
        error={error}
        onConfirm={handleConfirm}
        onClose={() => !sending && setOpen(false)}
      />
    </>
  );
}
