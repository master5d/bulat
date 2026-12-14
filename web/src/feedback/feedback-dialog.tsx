import { Button } from "@desops/ui-kit/components/button";
import { cn } from "@desops/ui-kit/lib/utils";
import { Camera, CircleCheck, Clock, FileText, Paperclip, ScreenShare } from "lucide-react";
import { type ChangeEvent, type FormEvent, useEffect, useRef, useState } from "react";

import type { ApiError } from "../api/client";
import { ErrorLine } from "../components/block";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/dialog";
import { failureOf, FieldError } from "../components/field-error";
import { TextArea } from "../components/text-area";
import { t } from "../i18n/t";
import { newId } from "../worker/new-id";
import {
  type AddRefusal,
  ATTACH_MIMES,
  checkAdd,
  type FeedbackAttachment,
  FeedbackSendError,
  toAttachment,
} from "./attachments";
import { captureScreen } from "./screenshot";
import { buildVersion, UNKNOWN_VERSION } from "./version";

export const FEEDBACK_KINDS = ["bug", "inconvenience", "idea"] as const;
export type FeedbackKind = (typeof FEEDBACK_KINDS)[number];
export type FeedbackApp = "office" | "worker" | "master";

// A type, not an interface: the offline queue keeps bodies as Record<string, unknown>.
export type FeedbackBody = { id: string; kind: FeedbackKind; text: string; screen: string; app: FeedbackApp };

export const TEXT_MAX = 4000;
export const SCREEN_MAX = 255;

// The path of the screen as the server takes it: no query or hash, at most 255 characters.
export function screenOf(pathname: string): string {
  return (pathname.split(/[?#]/)[0] || "/").slice(0, SCREEN_MAX);
}

// The draft lives in sessionStorage until it is sent: it survives a reload of the tab and dies with it. It keeps the id
// too, so a retry after a lost reply is the same message (the server answers 200 with the same record).
type Draft = { id: string; kind: FeedbackKind; text: string };

const DRAFT_PREFIX = "bulat.feedback.draft:";

function readDraft(key: string): Draft | null {
  try {
    const raw = sessionStorage.getItem(DRAFT_PREFIX + key);
    if (raw === null) return null;
    const value = JSON.parse(raw) as Partial<Draft>;
    if (typeof value.id !== "string" || typeof value.text !== "string") return null;
    const kind = FEEDBACK_KINDS.find((candidate) => candidate === value.kind) ?? "bug";
    return { id: value.id, kind, text: value.text };
  } catch {
    return null;
  }
}

function writeDraft(key: string, draft: Draft): void {
  try {
    sessionStorage.setItem(DRAFT_PREFIX + key, JSON.stringify(draft));
  } catch {
    // A full or closed storage loses only the draft, never the dialog.
  }
}

function clearDraft(key: string): void {
  try {
    sessionStorage.removeItem(DRAFT_PREFIX + key);
  } catch {
    // ignore
  }
}

function freshDraft(): Draft {
  return { id: newId(), kind: "bug", text: "" };
}

export interface FeedbackDialogProps {
  open: boolean;
  onClose: () => void;
  app: FeedbackApp;
  // Whose draft: the login of the office user, the device and worker on the tablet.
  draftKey: string;
  screen: string;
  // The attachments go with the body: they live in the state of the dialog until it is sent, never in the draft.
  send: (body: FeedbackBody, files: FeedbackAttachment[]) => Promise<void>;
  // The worker app puts the message into the offline queue: the words after it say so instead of "received".
  queued?: boolean;
}

type Phase = "edit" | "sending" | "done";

const TEXT_ID = "feedback-text";

type AttachError = AddRefusal | "shot";

type AttachState = { files: FeedbackAttachment[]; error: AttachError | null };

const NO_ATTACH: AttachState = { files: [], error: null };

type FocusTarget = "shot" | "attach" | { id: string };

const ATTACH_WORDS = {
  count: "feedback.attach_count",
  size: "feedback.attach_size",
  type: "feedback.attach_type",
  shot: "feedback.screenshot_failed",
} as const;

const MIB = 1024 * 1024;

export function sizeText(size: number): string {
  if (size < MIB) return t("feedback.attach_kb", { n: String(Math.max(1, Math.round(size / 1024))) });
  return t("feedback.attach_mb", { n: (size / MIB).toFixed(1).replace(".", ",") });
}

// A thumbnail of a picture from its own bytes; the object URL dies with the row. Its name stands next to it, so for a
// screen reader the picture is decoration (alt="").
function Thumb({ file }: { file: FeedbackAttachment }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    const next = URL.createObjectURL(new Blob([file.bytes], { type: file.mime }));
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [file]);
  if (url === null) return <span aria-hidden="true" className="size-12 shrink-0 rounded-md bg-surface-variant" />;
  return <img src={url} alt="" className="size-12 shrink-0 rounded-md border border-outline object-cover" />;
}

// The field with an error takes the focus, so its words are read out with it.
function focusText(): void {
  document.getElementById(TEXT_ID)?.focus();
}

export function FeedbackDialog({ open, onClose, app, draftKey, screen, send, queued = false }: FeedbackDialogProps) {
  const [draft, setDraft] = useState<Draft>(freshDraft);
  const [phase, setPhase] = useState<Phase>("edit");
  const [fieldError, setFieldError] = useState<string | undefined>(undefined);
  const [formError, setFormError] = useState<ApiError | null>(null);
  const [doneText, setDoneText] = useState("");
  const [version, setVersion] = useState<string | null>(null);
  // The files and the words about the last refusal change together, always from the latest state: a file is read
  // asynchronously, and the list may have changed meanwhile.
  const [attach, setAttach] = useState<AttachState>(NO_ATTACH);
  const { files, error: attachError } = attach;
  // The files that reached the server in a send that failed later: they are marked and cannot be removed.
  const [sent, setSent] = useState<ReadonlySet<string>>(() => new Set());
  const [shooting, setShooting] = useState(false);
  const [reading, setReading] = useState(0);
  const pickRef = useRef<HTMLInputElement>(null);
  const cameraRef = useRef<HTMLInputElement>(null);
  const shotButtonRef = useRef<HTMLButtonElement>(null);
  const attachButtonRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  // Where the focus goes after the next render: the screenshot button, a remove button of a file, or "Attach a file".
  const focusNext = useRef<FocusTarget | null>(null);
  const touch = app !== "office";
  const busy = shooting || reading > 0;

  useEffect(() => {
    const target = focusNext.current;
    if (target === null || busy) return;
    focusNext.current = null;
    if (target === "shot") {
      shotButtonRef.current?.focus();
      return;
    }
    const button = target === "attach" ? null : listRef.current?.querySelector<HTMLButtonElement>(`[data-remove-id="${target.id}"]`);
    (button ?? attachButtonRef.current)?.focus();
  }, [attach, busy]);

  useEffect(() => {
    if (!open) return;
    setDraft(readDraft(draftKey) ?? freshDraft());
    setPhase("edit");
    setFieldError(undefined);
    setFormError(null);
    setAttach((current) => ({ ...current, error: null }));
    let alive = true;
    void buildVersion().then((value) => {
      if (alive) setVersion(value);
    });
    return () => {
      alive = false;
    };
  }, [open, draftKey]);

  const change = (next: Draft) => {
    setDraft(next);
    writeDraft(draftKey, next);
    setFieldError(undefined);
  };

  const submit = async () => {
    if (phase === "sending" || busy) return;
    const text = draft.text.trim();
    // The server limits characters (code points), not UTF-16 units: an emoji is one character, not two.
    if (text === "" || [...text].length > TEXT_MAX) {
      setFieldError(t(text === "" ? "feedback.text_required" : "feedback.text_too_long"));
      focusText();
      return;
    }
    setPhase("sending");
    setFieldError(undefined);
    setFormError(null);
    try {
      await send({ id: draft.id, kind: draft.kind, text, screen, app }, files);
      clearDraft(draftKey);
      setDraft(freshDraft());
      setAttach(NO_ATTACH);
      setSent(new Set());
      const online = typeof navigator === "undefined" || navigator.onLine !== false;
      setDoneText(queued ? t(online ? "feedback.queued" : "feedback.will_send") : t("feedback.thanks"));
      setPhase("done");
    } catch (caught) {
      // A send without steps (the queue) fails as a whole, like the feedback step.
      const failed = caught instanceof FeedbackSendError ? caught : null;
      const failure = failureOf(failed === null ? caught : failed.error, (path) => path === "text");
      const conflict = failure.form?.code === "feedback_conflict";
      if (failed?.step === "file") {
        // The feedback is on the server under its id: the id stays. A conflict here is the id of the file taken by
        // another message, so that file goes again under a new id.
        setSent((current) => new Set([...current, ...failed.sent]));
        const fileId = failed.fileId;
        if (conflict && fileId !== null) {
          setAttach((current) => ({
            ...current,
            files: current.files.map((file) => (file.id === fileId ? { ...file, id: newId() } : file)),
          }));
        }
      } else if (conflict) {
        // The id of the message is taken by another author (409 feedback_conflict): the next send goes under a new
        // id, and nothing of it is on the server yet.
        change({ ...draft, id: newId() });
        setSent(new Set());
      }
      setFieldError(failure.fields.text);
      setFormError(failure.form);
      setPhase("edit");
      if (failure.fields.text !== undefined) focusText();
    }
  };

  // Files are added one by one against the limits; a refused one leaves the text and the others as they are. A file
  // that cannot fit even alone is not read. The limits are checked against the list as it is when the reading ends;
  // meanwhile send, screenshot and remove wait.
  const addFiles = async (picked: File[]) => {
    setReading((n) => n + 1);
    try {
      const read = await Promise.all(
        picked.map(async (file) => (checkAdd([], file.size, file.type) === null ? toAttachment(file) : null)),
      );
      setAttach((current) => {
        let next = current.files;
        let refusal: AddRefusal | null = null;
        picked.forEach((file, i) => {
          const reason = checkAdd(next, file.size, file.type);
          const attachment = read[i];
          if (reason !== null || !attachment) {
            refusal = reason ?? "type";
            return;
          }
          next = [...next, attachment];
        });
        return { files: next, error: refusal };
      });
    } finally {
      setReading((n) => n - 1);
    }
  };

  const onPick = (event: ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(event.target.files ?? []);
    // The same file can be chosen again after it was removed.
    event.target.value = "";
    void addFiles(picked);
  };

  const shoot = async () => {
    if (busy) return;
    setShooting(true);
    setAttach((current) => ({ ...current, error: null }));
    try {
      const shot = await captureScreen();
      setAttach((current) => {
        const reason = checkAdd(current.files, shot.size, shot.mime);
        return reason === null ? { files: [...current.files, shot], error: null } : { ...current, error: reason };
      });
    } catch {
      setAttach((current) => ({ ...current, error: "shot" }));
    } finally {
      // The button was off while the picture was taken; the focus goes back to it once it is on again.
      focusNext.current = "shot";
      setShooting(false);
    }
  };

  // The focus goes to the next file that can still be removed, or the one before, or to "Attach a file".
  const remove = (id: string) => {
    const index = files.findIndex((file) => file.id === id);
    const removable = (file: FeedbackAttachment | undefined) => file !== undefined && !sent.has(file.id);
    const after = files.slice(index + 1).find(removable);
    const before = files.slice(0, Math.max(index, 0)).reverse().find(removable);
    const target = after ?? before;
    focusNext.current = target === undefined ? "attach" : { id: target.id };
    setAttach((current) => ({ files: current.files.filter((file) => file.id !== id), error: null }));
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void submit();
  };

  const sending = phase === "sending";
  const shownVersion = version === null || version === UNKNOWN_VERSION ? t("feedback.version_unknown") : version;
  const buttonClass = touch ? "min-h-touch px-6 text-sm" : undefined;

  return (
    <Dialog open={open} onOpenChange={(next) => (!next && !sending ? onClose() : undefined)}>
      {/* The text takes the focus through Radix, not autoFocus: autoFocus ran first, so the dialog took the textarea
          for its opener and the focus fell to body on close instead of going back to the button. */}
      <DialogContent
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          focusText();
        }}
      >
        <DialogHeader>
          <DialogTitle>{t("feedback.title")}</DialogTitle>
          <DialogDescription>{t("feedback.description")}</DialogDescription>
        </DialogHeader>

        {phase === "done" ? (
          <div className="flex flex-col gap-4">
            <p role="status" className="flex items-center gap-2 text-sm text-text-primary">
              {queued ? (
                <Clock aria-hidden="true" className="size-5 shrink-0 text-primary" />
              ) : (
                <CircleCheck aria-hidden="true" className="size-5 shrink-0 text-status-good" />
              )}
              <span>{doneText}</span>
            </p>
            <div className="flex justify-end">
              <Button type="button" size={touch ? "default" : "sm"} className={buttonClass} onClick={onClose}>
                {t("feedback.close")}
              </Button>
            </div>
          </div>
        ) : (
          <form onSubmit={onSubmit} className="flex flex-col gap-4" noValidate>
            <fieldset className="flex flex-col gap-1" disabled={sending}>
              <legend className="mb-1 text-sm font-medium text-text-primary">{t("feedback.kind")}</legend>
              <div className={cn("flex flex-wrap", touch ? "gap-2" : "gap-4")}>
                {FEEDBACK_KINDS.map((kind) => (
                  <label
                    key={kind}
                    className={cn(
                      "inline-flex items-center gap-2 text-sm text-text-primary",
                      touch ? "min-h-touch rounded-md border border-outline px-4" : "h-8",
                    )}
                  >
                    <input
                      type="radio"
                      name="feedback-kind"
                      value={kind}
                      checked={draft.kind === kind}
                      onChange={() => change({ ...draft, kind })}
                      className="size-4 shrink-0 accent-primary focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary"
                    />
                    <span>{t(`feedback.kind.${kind}`)}</span>
                  </label>
                ))}
              </div>
            </fieldset>

            <div className="flex flex-col gap-1">
              <label htmlFor={TEXT_ID} className="text-sm font-medium text-text-primary">
                {t("feedback.text")}
              </label>
              <TextArea
                id={TEXT_ID}
                rows={touch ? 5 : 6}
                value={draft.text}
                onChange={(event) => change({ ...draft, text: event.target.value })}
                disabled={sending}
                aria-invalid={fieldError !== undefined ? true : undefined}
                aria-describedby={fieldError !== undefined ? "feedback-text-error feedback-context" : "feedback-context"}
              />
              <FieldError id="feedback-text-error" text={fieldError} />
              <p id="feedback-context" className="text-dense text-text-secondary">
                {t("feedback.context", { screen, version: shownVersion })}
              </p>
            </div>

            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size={touch ? "default" : "sm"}
                  className={cn("gap-2", buttonClass)}
                  ref={shotButtonRef}
                  disabled={sending || busy}
                  onClick={() => void shoot()}
                >
                  <ScreenShare aria-hidden="true" className="size-4 shrink-0" />
                  <span>{shooting ? t("feedback.screenshot_busy") : t("feedback.screenshot")}</span>
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size={touch ? "default" : "sm"}
                  className={cn("gap-2", buttonClass)}
                  ref={attachButtonRef}
                  disabled={sending || shooting}
                  onClick={() => pickRef.current?.click()}
                >
                  <Paperclip aria-hidden="true" className="size-4 shrink-0" />
                  <span>{t("feedback.attach")}</span>
                </Button>
                {touch && (
                  <Button
                    type="button"
                    variant="outline"
                    size="default"
                    className={cn("gap-2", buttonClass)}
                    disabled={sending || shooting}
                    onClick={() => cameraRef.current?.click()}
                  >
                    <Camera aria-hidden="true" className="size-4 shrink-0" />
                    <span>{t("feedback.camera")}</span>
                  </Button>
                )}
                <input
                  ref={pickRef}
                  type="file"
                  multiple
                  accept={ATTACH_MIMES.join(",")}
                  hidden
                  tabIndex={-1}
                  onChange={onPick}
                />
                {touch && (
                  <input
                    ref={cameraRef}
                    type="file"
                    accept="image/*"
                    capture="environment"
                    hidden
                    tabIndex={-1}
                    onChange={onPick}
                  />
                )}
              </div>
              <div aria-live="polite">
                <FieldError id="feedback-attach-error" text={attachError === null ? undefined : t(ATTACH_WORDS[attachError])} />
              </div>
              {files.length > 0 && (
                <ul ref={listRef} aria-label={t("feedback.attach_list")} className="flex flex-col gap-2">
                  {files.map((file) => (
                    <li key={file.id} className="flex items-center gap-3 rounded-md border border-outline px-2 py-1">
                      {file.mime.startsWith("image/") ? (
                        <Thumb file={file} />
                      ) : (
                        <FileText aria-hidden="true" className="size-6 shrink-0 text-text-secondary" />
                      )}
                      <span className="flex min-w-0 flex-1 flex-col">
                        <span className="truncate text-sm text-text-primary">{file.name}</span>
                        <span className="text-dense text-text-secondary">{sizeText(file.size)}</span>
                      </span>
                      {sent.has(file.id) ? (
                        // Already on the server after a send that failed later: it cannot be taken back from here.
                        <span className="flex shrink-0 items-center gap-1 px-2 text-sm text-text-secondary">
                          <CircleCheck aria-hidden="true" className="size-4 shrink-0 text-status-good" />
                          <span>{t("feedback.attach_sent")}</span>
                        </span>
                      ) : (
                        <Button
                          type="button"
                          variant="ghost"
                          size={touch ? "default" : "sm"}
                          className={buttonClass}
                          data-remove-id={file.id}
                          disabled={sending || busy}
                          aria-label={`${t("feedback.attach_remove")}: ${file.name}`}
                          onClick={() => remove(file.id)}
                        >
                          {t("feedback.attach_remove")}
                        </Button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {formError !== null && <ErrorLine error={formError} onRetry={() => void submit()} />}

            <div className="flex flex-wrap justify-end gap-2">
              <Button
                type="button"
                variant="ghost"
                size={touch ? "default" : "sm"}
                className={buttonClass}
                disabled={sending}
                onClick={onClose}
              >
                {t("feedback.keep")}
              </Button>
              <Button type="submit" size={touch ? "default" : "sm"} className={buttonClass} disabled={sending || busy}>
                {sending ? t("common.sending") : t("feedback.send")}
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
