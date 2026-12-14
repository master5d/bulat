import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useEffect, useState } from "react";

import { ApiError, apiFetch, errorText } from "../api/client";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/dialog";
import { FormField } from "../components/form-field";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";

export interface PinDialogProps {
  worker: {
    id: string;
    full_name?: string;
    personnel_no?: string;
  } | null;
  open?: boolean;
  onClose?: () => void;
  onDone: () => void;
}

const PIN_REGEX = /^[0-9]{4,6}$/;

export function PinDialog({ worker, open = true, onClose, onDone }: PinDialogProps) {
  const [pin, setPin] = useState("");
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [serverError, setServerError] = useState<ApiError | null>(null);

  const isOpen = open && worker !== null;

  useEffect(() => {
    if (isOpen) {
      setPin("");
      setFieldError(null);
      setServerError(null);
    }
  }, [isOpen]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!worker) return;

    if (!PIN_REGEX.test(pin)) {
      setFieldError(t("credentials.pin_invalid"));
      return;
    }

    setSending(true);
    setFieldError(null);
    setServerError(null);
    try {
      await apiFetch<{ worker_id: string; pin_set_at: string }>(`/workers/${worker.id}/pin`, {
        method: "PUT",
        json: { pin },
      });
      onDone();
      onClose?.();
    } catch (err) {
      if (err instanceof ApiError) {
        setServerError(err);
      } else {
        setServerError(new ApiError(0, "network_error", null));
      }
    } finally {
      setSending(false);
    }
  };

  return (
    <Dialog open={isOpen} onOpenChange={(next) => (!next && !sending ? onClose?.() : undefined)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("credentials.pin_title")}</DialogTitle>
          {worker?.full_name && (
            <DialogDescription>{worker.full_name}</DialogDescription>
          )}
        </DialogHeader>

        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          <FormField
            id="worker-pin"
            label={t("credentials.pin_label")}
            error={fieldError ?? (serverError ? errorText(serverError) : undefined)}
          >
            {(aria) => (
              <TextInput
                {...aria}
                type="password"
                inputMode="numeric"
                pattern="[0-9]*"
                maxLength={6}
                value={pin}
                onChange={(e) => {
                  setPin(e.target.value);
                  setFieldError(null);
                  setServerError(null);
                }}
                disabled={sending}
                autoFocus
              />
            )}
          </FormField>

          <div className="flex justify-end gap-2">
            {onClose && (
              <Button type="button" size="sm" variant="ghost" disabled={sending} onClick={onClose}>
                {t("credentials.issue_badge_keep")}
              </Button>
            )}
            <Button type="submit" size="sm" disabled={sending}>
              {sending ? t("common.sending") : t("credentials.pin_submit")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
