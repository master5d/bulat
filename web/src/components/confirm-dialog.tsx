import { Button } from "@desops/ui-kit/components/button";
import { OctagonAlert } from "lucide-react";

import type { ApiError } from "../api/client";
import { t } from "../i18n/t";
import { ErrorLine } from "./block";
import { DangerButton } from "./danger-button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "./dialog";

export type ConfirmDialogProps = {
  open: boolean;
  title: string;
  text: string;
  confirm: string;
  keep: string;
  // The words of the confirm button while the request is on its way; the common sending words by default.
  sendingText?: string;
  danger?: boolean;
  sending: boolean;
  error: ApiError | null;
  onConfirm: () => void;
  onClose: () => void;
};

// A step that is hard or impossible to take back asks first: no request leaves before the confirm button of this
// dialog. Escape, the overlay and the keep button close it and send nothing. A refusal of the server stays in the
// dialog, in words by code, next to the button that caused it. With danger the confirm button is a DangerButton with an
// icon, so the meaning does not rest on color alone. The words of the step come from the caller, only the sending
// words have a default. A candidate for the kit (logs/desops.log).
export function ConfirmDialog(props: ConfirmDialogProps) {
  const { open, title, text, confirm, keep, sendingText, danger = false, sending, error, onConfirm, onClose } = props;
  const label = sending ? (sendingText ?? t("common.sending")) : confirm;
  return (
    <Dialog open={open} onOpenChange={(next) => (next || sending ? undefined : onClose())}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{text}</DialogDescription>
        </DialogHeader>
        {error !== null && <ErrorLine error={error} />}
        <div className="flex justify-end gap-2">
          <Button type="button" size="sm" variant="ghost" disabled={sending} onClick={onClose}>
            {keep}
          </Button>
          {danger ? (
            <DangerButton type="button" size="sm" disabled={sending} onClick={onConfirm}>
              <OctagonAlert aria-hidden="true" className="mr-1 size-4" />
              {label}
            </DangerButton>
          ) : (
            <Button type="button" size="sm" disabled={sending} onClick={onConfirm}>
              {label}
            </Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
