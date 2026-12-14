import { Button } from "@desops/ui-kit/components/button";
import { cn } from "@desops/ui-kit/lib/utils";
import { MessageSquare } from "lucide-react";
import { useState } from "react";
import { useLocation } from "react-router";

import { t } from "../i18n/t";
import type { FeedbackAttachment } from "./attachments";
import { type FeedbackApp, type FeedbackBody, FeedbackDialog, screenOf } from "./feedback-dialog";

export interface FeedbackButtonProps {
  app: FeedbackApp;
  draftKey: string;
  send: (body: FeedbackBody, files: FeedbackAttachment[]) => Promise<void>;
  queued?: boolean;
}

// The floating "Report" button: a visible word next to the icon, reachable by keyboard, at the bottom right. In the
// cockpit it sits in the corner; in the worker app it stands above the bottom navigation (WorkerShell leaves room for
// it) and has the touch height of the worker screens. It is not printed. Only screens after sign-in render it.
export function FeedbackButton({ app, draftKey, send, queued = false }: FeedbackButtonProps) {
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  const touch = app !== "office";
  return (
    <>
      <Button
        type="button"
        variant="outline"
        size={touch ? "default" : "sm"}
        onClick={() => setOpen(true)}
        // The button stays off the screenshot of the screen it sits on.
        data-feedback-exclude=""
        className={cn(
          "fixed right-4 z-30 gap-2 border-outline bg-surface shadow-md print:hidden",
          touch ? "bottom-20 min-h-touch px-5 text-sm" : "bottom-4",
        )}
      >
        <MessageSquare aria-hidden="true" className="size-4 shrink-0" />
        <span>{t("feedback.open")}</span>
      </Button>
      <FeedbackDialog
        open={open}
        onClose={() => setOpen(false)}
        app={app}
        draftKey={draftKey}
        screen={screenOf(pathname)}
        send={send}
        queued={queued}
      />
    </>
  );
}
