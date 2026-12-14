import { Button } from "@desops/ui-kit/components/button";
import { useState } from "react";

import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/dialog";
import { TextArea } from "../components/text-area";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import type { BlockReason } from "../tasks/tasks-api";

const QUANTITY = /^\d+(\.\d{1,3})?$/;

// "2026-12-09T14:30" of the browser zone: the device clock is what a worker sees (same as the forgotten timer).
function localValue(ms: number): string {
  const d = new Date(ms);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

// Time of the end of a long segment: not before the start and not after now, else null.
export function parseEnd(value: string, startMs: number, nowMs: number): number | null {
  const ms = Date.parse(value);
  return Number.isNaN(ms) || ms < startMs || ms > nowMs ? null : ms;
}

export interface SubmitResult {
  endedAt: number;
  quantity: string | null;
}

// "Сдал": asks the quantity of a piece worker and, for a segment longer than the forgotten-timer threshold, the end time.
export function SubmitDialog({
  open,
  startMs,
  nowMs,
  needsEnd,
  needsQuantity,
  unit,
  onCancel,
  onConfirm,
}: {
  open: boolean;
  startMs: number;
  nowMs: number;
  needsEnd: boolean;
  needsQuantity: boolean;
  unit?: string | null;
  onCancel: () => void;
  onConfirm: (result: SubmitResult) => void;
}) {
  const [end, setEnd] = useState("");
  const [quantity, setQuantity] = useState("");
  const [error, setError] = useState<string | null>(null);

  function confirm() {
    // A fresh clock, not the tick of the screen; the end is never before the start.
    const fresh = Date.now();
    let endedAt = Math.max(fresh, startMs);
    if (needsEnd) {
      const parsed = parseEnd(end, startMs, fresh);
      if (parsed === null) {
        setError(t("worker.timer.invalid_end"));
        return;
      }
      endedAt = parsed;
    }
    let qty: string | null = null;
    if (needsQuantity) {
      qty = quantity.trim().replace(",", ".");
      if (!QUANTITY.test(qty) || parseFloat(qty) <= 0) {
        setError(t("worker.timer.invalid_quantity"));
        return;
      }
    }
    setError(null);
    onConfirm({ endedAt, quantity: qty });
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) onCancel(); }}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{t("worker.tasks.submit_title")}</DialogTitle>
          <DialogDescription>{t("worker.tasks.submit_hint")}</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-3">
          {needsEnd && (
            <label className="flex flex-col gap-1 text-sm">
              {t("worker.timer.end_time")}
              <TextInput
                type="datetime-local"
                value={end}
                max={localValue(nowMs)}
                onChange={(e) => setEnd(e.target.value)}
              />
            </label>
          )}
          {needsQuantity && (
            <label className="flex flex-col gap-1 text-sm">
              {unit ? t("worker.timer.quantity_label", { unit }) : t("worker.timer.quantity_title")}
              <TextInput inputMode="decimal" value={quantity} onChange={(e) => setQuantity(e.target.value)} />
            </label>
          )}
          {error && <p role="alert" className="text-sm text-status-critical">{error}</p>}
          <div className="flex gap-2">
            <Button type="button" className="min-h-touch flex-1" onClick={confirm}>{t("worker.tasks.submit_confirm")}</Button>
            <Button type="button" variant="outline" className="min-h-touch" onClick={onCancel}>{t("worker.tasks.cancel")}</Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export interface BlockResult {
  reason: BlockReason;
  note: string;
  endedAt: number;
}

// "Не могу": big buttons with the reasons; a reason with requires_note needs the text; a long started segment needs the end time.
export function BlockDialog({
  open,
  reasons,
  startMs,
  nowMs,
  needsEnd,
  onCancel,
  onConfirm,
}: {
  open: boolean;
  reasons: BlockReason[];
  startMs: number | null;
  nowMs: number;
  needsEnd: boolean;
  onCancel: () => void;
  onConfirm: (result: BlockResult) => void;
}) {
  const [reason, setReason] = useState<BlockReason | null>(null);
  const [note, setNote] = useState("");
  const [end, setEnd] = useState("");
  const [error, setError] = useState<string | null>(null);

  function confirm() {
    if (reason === null) {
      setError(t("worker.tasks.block_choose"));
      return;
    }
    if (reason.requires_note && note.trim() === "") {
      setError(t("worker.tasks.block_note_required"));
      return;
    }
    const fresh = Date.now();
    let endedAt = startMs === null ? fresh : Math.max(fresh, startMs);
    if (needsEnd && startMs !== null) {
      const parsed = parseEnd(end, startMs, fresh);
      if (parsed === null) {
        setError(t("worker.timer.invalid_end"));
        return;
      }
      endedAt = parsed;
    }
    setError(null);
    onConfirm({ reason, note, endedAt });
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) onCancel(); }}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{t("worker.tasks.block_title")}</DialogTitle>
          <DialogDescription>{t("worker.tasks.block_hint")}</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-2" role="group" aria-label={t("worker.tasks.block_title")}>
            {reasons.map((item) => (
              <Button
                key={item.id}
                type="button"
                variant={reason?.id === item.id ? "default" : "outline"}
                aria-pressed={reason?.id === item.id}
                className="min-h-touch w-full justify-start text-base"
                onClick={() => { setReason(item); setError(null); }}
              >
                {item.name}
              </Button>
            ))}
          </div>
          <label className="flex flex-col gap-1 text-sm">
            {t("worker.tasks.block_note")}
            <TextArea maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          {needsEnd && (
            <label className="flex flex-col gap-1 text-sm">
              {t("worker.timer.end_time")}
              <TextInput
                type="datetime-local"
                value={end}
                max={localValue(nowMs)}
                onChange={(e) => setEnd(e.target.value)}
              />
            </label>
          )}
          {error && <p role="alert" className="text-sm text-status-critical">{error}</p>}
          <div className="flex gap-2">
            <Button type="button" className="min-h-touch flex-1" onClick={confirm}>{t("worker.tasks.block_confirm")}</Button>
            <Button type="button" variant="outline" className="min-h-touch" onClick={onCancel}>{t("worker.tasks.cancel")}</Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

// "Остановить и начать": one button, the other work on this device goes first.
export function StopFirstDialog({
  open,
  what,
  onCancel,
  onConfirm,
}: {
  open: boolean;
  what: string;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) onCancel(); }}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{t("worker.tasks.stop_title")}</DialogTitle>
          <DialogDescription>{what}</DialogDescription>
        </DialogHeader>
        <div className="flex gap-2">
          <Button type="button" className="min-h-touch flex-1" onClick={onConfirm}>{t("worker.tasks.stop_and_start")}</Button>
          <Button type="button" variant="outline" className="min-h-touch" onClick={onCancel}>{t("worker.tasks.cancel")}</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

// A forgotten timer is stopped by another start: the worker names the end time of its last segment first.
export function EndTimeDialog({
  open,
  startMs,
  nowMs,
  onCancel,
  onConfirm,
}: {
  open: boolean;
  startMs: number;
  nowMs: number;
  onCancel: () => void;
  onConfirm: (endedAt: number) => void;
}) {
  const [end, setEnd] = useState("");
  const [error, setError] = useState<string | null>(null);

  function confirm() {
    const parsed = parseEnd(end, startMs, nowMs);
    if (parsed === null) {
      setError(t("worker.timer.invalid_end"));
      return;
    }
    setError(null);
    onConfirm(parsed);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) onCancel(); }}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{t("worker.timer.end_time")}</DialogTitle>
          <DialogDescription>{t("worker.timer.forgotten_banner")}</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-3">
          <TextInput type="datetime-local" aria-label={t("worker.timer.end_time")} value={end} max={localValue(nowMs)} onChange={(e) => setEnd(e.target.value)} />
          {error && <p role="alert" className="text-sm text-status-critical">{error}</p>}
          <div className="flex gap-2">
            <Button type="button" className="min-h-touch flex-1" onClick={confirm}>{t("worker.tasks.stop_and_start")}</Button>
            <Button type="button" variant="outline" className="min-h-touch" onClick={onCancel}>{t("worker.tasks.cancel")}</Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
