import { Button } from "@desops/ui-kit/components/button";
import { Label } from "@desops/ui-kit/components/label";
import { createContext, useContext, useId, useState } from "react";

import { ApiError, apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { Block, ErrorLine } from "../components/block";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/dialog";
import { Select } from "../components/select";
import { StatusBadge, type StatusTone } from "../components/status-badge";
import { Tabs } from "../components/tabs";
import { TextArea } from "../components/text-area";
import { t } from "../i18n/t";
import { actorText } from "../lib/actor";
import type { FeedbackApp, FeedbackKind } from "./feedback-dialog";
import { FeedbackFiles, type FeedbackFileMeta } from "./feedback-files";

export const FEEDBACK_STATUSES = ["new", "in_progress", "done"] as const;
export type FeedbackStatus = (typeof FEEDBACK_STATUSES)[number];

// A row of GET /feedback (the owner's view): the note and the lab mark come along, unlike in the author's reply.
export type FeedbackRow = {
  id: string;
  created_at: string;
  kind: FeedbackKind;
  text: string;
  screen: string;
  app: FeedbackApp;
  author_kind: string;
  author: string;
  role: string | null;
  version: string;
  status: FeedbackStatus;
  status_note: string | null;
  lab_pulled_at: string | null;
  files: FeedbackFileMeta[];
};

type Filter = FeedbackStatus | "all";
const FILTERS: Filter[] = ["new", "in_progress", "done", "all"];

// The page reads this many; the counter reads up to the server cap and says "500+" past it.
const PAGE_LIMIT = 200;
export const COUNT_LIMIT = 500;
export const NEW_FEEDBACK_PATH = `/feedback?status=new&limit=${COUNT_LIMIT}`;
const NOTE_MAX = 2000;

const TONE: Record<FeedbackStatus, StatusTone> = {
  new: "warning",
  in_progress: "neutral",
  done: "good",
};

// The shell keeps the counter of new ones; a status change on the page asks it to read again at once.
export const FeedbackCountContext = createContext<() => void>(() => undefined);

const moment = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "long",
  hour: "2-digit",
  minute: "2-digit",
});

// A message came at a point in time: shown in the time zone of the browser that reads the cockpit, like the feed.
export function feedbackTime(at: string): string {
  return moment.format(new Date(at));
}

export function countText(count: number): string {
  return count >= COUNT_LIMIT ? `${COUNT_LIMIT}+` : String(count);
}

function asApiError(caught: unknown): ApiError {
  return caught instanceof ApiError ? caught : new ApiError(0, "unexpected_error", null);
}

function newestFirst(rows: FeedbackRow[]): FeedbackRow[] {
  return [...rows].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
}

function StatusChange({ item, onDone }: { item: FeedbackRow; onDone: () => void }) {
  const statusId = useId();
  const noteId = useId();
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<FeedbackStatus>(item.status);
  const [note, setNote] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  function start() {
    setStatus(item.status);
    setNote(item.status_note ?? "");
    setError(null);
    setOpen(true);
  }

  function close() {
    if (!sending) setOpen(false);
  }

  async function save() {
    if (sending) return;
    setSending(true);
    setError(null);
    const trimmed = note.trim();
    const json = trimmed.length > 0 ? { status, note: trimmed } : { status };
    try {
      await apiFetch(`/feedback/${item.id}/status`, { method: "PUT", json });
      setOpen(false);
      onDone();
    } catch (caught) {
      setError(asApiError(caught));
    } finally {
      setSending(false);
    }
  }

  return (
    <>
      <div>
        <Button size="sm" variant="outline" onClick={start}>
          {t("feedback.page.change")}
        </Button>
      </div>
      <Dialog open={open} onOpenChange={(isOpen) => (isOpen ? undefined : close())}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("feedback.page.change_title")}</DialogTitle>
            <DialogDescription>{t("feedback.page.change_hint")}</DialogDescription>
          </DialogHeader>
          <form
            className="flex flex-col gap-3"
            onSubmit={(event) => {
              event.preventDefault();
              void save();
            }}
          >
            <div className="flex flex-col gap-1">
              <Label htmlFor={statusId}>{t("feedback.page.status")}</Label>
              <Select
                id={statusId}
                value={status}
                onChange={(event) => {
                  const next = FEEDBACK_STATUSES.find((value) => value === event.target.value);
                  if (next !== undefined) setStatus(next);
                }}
              >
                {FEEDBACK_STATUSES.map((value) => (
                  <option key={value} value={value}>
                    {t(`feedback.status.${value}`)}
                  </option>
                ))}
              </Select>
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor={noteId}>{t("feedback.page.note")}</Label>
              <TextArea id={noteId} value={note} maxLength={NOTE_MAX} onChange={(event) => setNote(event.target.value)} />
            </div>
            {error !== null && <ErrorLine error={error} />}
            <div className="flex justify-end gap-2">
              <Button type="button" size="sm" variant="ghost" disabled={sending} onClick={close}>
                {t("feedback.page.cancel")}
              </Button>
              <Button type="submit" size="sm" disabled={sending}>
                {sending ? t("feedback.page.saving") : t("feedback.page.save")}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}

function FeedbackItem({ item, onDone }: { item: FeedbackRow; onDone: () => void }) {
  return (
    <li className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <StatusBadge tone={TONE[item.status]} label={t(`feedback.status.${item.status}`)} />
        <span className="text-sm font-medium text-text-primary">{t(`feedback.kind.${item.kind}`)}</span>
        <span className="text-sm text-text-secondary">{feedbackTime(item.created_at)}</span>
      </div>
      <p className="whitespace-pre-wrap break-words text-sm text-text-primary">{item.text}</p>
      <FeedbackFiles feedbackId={item.id} files={item.files} />
      <p className="flex flex-wrap gap-x-4 text-dense text-text-secondary">
        <span className="break-all">{t("feedback.page.screen", { screen: item.screen })}</span>
        <span>{t(`feedback.app.${item.app}`)}</span>
        <span>{t("feedback.page.author", { who: actorText(`${item.author_kind}:${item.author}`) })}</span>
        <span>{t("feedback.page.version", { version: item.version })}</span>
      </p>
      {item.status_note !== null && (
        <p className="whitespace-pre-wrap text-sm text-text-primary">
          {t("feedback.page.note_value", { note: item.status_note })}
        </p>
      )}
      <StatusChange item={item} onDone={onDone} />
    </li>
  );
}

// The owner's list of messages from every screen: new ones by default, newest first; a status change reads the list
// and the counter in the nav again.
export function FeedbackPage() {
  const [filter, setFilter] = useState<Filter>("new");
  const recount = useContext(FeedbackCountContext);
  const path = filter === "all" ? `/feedback?limit=${PAGE_LIMIT}` : `/feedback?status=${filter}&limit=${PAGE_LIMIT}`;
  const rows = useApi<FeedbackRow[]>(path, { refresh: true });

  function changed() {
    rows.reload();
    recount();
  }

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-lg font-semibold text-text-primary">{t("feedback.page.title")}</h1>
      <Tabs
        label={t("feedback.page.filter_label")}
        items={FILTERS.map((id) => ({ id, label: id === "all" ? t("feedback.page.tab.all") : t(`feedback.status.${id}`) }))}
        value={filter}
        onChange={setFilter}
      />
      <Block
        title={filter === "all" ? t("feedback.page.tab.all") : t(`feedback.status.${filter}`)}
        state={rows}
        empty={(list) => list.length === 0}
        emptyText={t("feedback.page.empty")}
      >
        {(list) => (
          <ul aria-label={t("feedback.page.list")} className="divide-y divide-surface-variant">
            {newestFirst(list).map((item) => (
              <FeedbackItem key={item.id} item={item} onDone={changed} />
            ))}
          </ul>
        )}
      </Block>
    </div>
  );
}
