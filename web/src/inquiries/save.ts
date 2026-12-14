import { Button } from "@desops/ui-kit/components/button";
import { CircleAlert } from "lucide-react";
import { createElement, type FormEvent, useRef, useState } from "react";

import { ApiError, apiFetch } from "../api/client";
import { ErrorLine } from "../components/block";
import { type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { hasKey, t } from "../i18n/t";
import type { InquiryCreateInput as HeaderFields } from "./inquiry-header-form";
import type { InquiryCard, OtherLineInput, PositionInput } from "./types";

type CalculationFields = {
  load_factor: string;
  urgency_factor: string;
  positions: PositionInput[];
  other_lines: OtherLineInput[];
};

export type InquiryUpdateBody = HeaderFields & CalculationFields & { revision: number };
export type InquiryChange = Partial<Omit<InquiryUpdateBody, "revision">>;

export function updateBody(card: InquiryCard, change: InquiryChange): InquiryUpdateBody {
  const { number, inquiry_date, client_name, title, counterparty_id, legal_entity_id,
    reply_due, note, load_factor, urgency_factor } = card.inquiry;
  return {
    number, inquiry_date, client_name, title, counterparty_id, legal_entity_id, reply_due, note,
    load_factor, urgency_factor, positions: card.positions ?? [], other_lines: card.other_lines ?? [], ...change,
    revision: card.inquiry.revision,
  };
}

export async function saveInquiry(id: string, body: InquiryUpdateBody): Promise<void> {
  await apiFetch(`/inquiries/${encodeURIComponent(id)}`, { method: "PUT", json: body });
}

export function isInquiryStale(error: ApiError | null): boolean {
  return error?.status === 409 && error.code === "inquiry_stale";
}

export function InquiryWriteError({ error, onReload, reloading }: { error: ApiError; onReload: () => void; reloading: boolean }) {
  if (!isInquiryStale(error)) return createElement(ErrorLine, { error });
  return createElement("div", { role: "alert", className: "flex flex-wrap items-center gap-2 text-sm text-text-primary" },
    createElement(CircleAlert, { "aria-hidden": true, className: "size-4 shrink-0 text-status-critical" }),
    createElement("span", null, t("inquiry.stale.text")),
    createElement(Button, { type: "button", size: "sm", variant: "outline", disabled: reloading, onClick: onReload }, t("inquiry.stale.reload")),
  );
}

type InvalidDetail = { position: number | null; line: number | null; field: string; reason: string };

function isIndex(value: unknown): value is number | null {
  return value === null || (typeof value === "number" && Number.isSafeInteger(value) && value > 0);
}

export function invalidOf(error: ApiError): InvalidDetail | null {
  if (error.code !== "inquiry_invalid" || error.detail === null || typeof error.detail !== "object") return null;
  const { position, line, field, reason } = error.detail as Record<string, unknown>;
  return isIndex(position) && isIndex(line) && typeof field === "string" && typeof reason === "string"
    ? { position, line, field, reason }
    : null;
}

export function reasonText(reason: string): string {
  const key = `inquiry.reason.${reason}`;
  return hasKey(key) ? t(key) : t("inquiry.reason.unknown", { reason });
}

type Fields = Failure["fields"];

export function useInquiryForm<T>(
  read: (fields: Fields) => T,
  onSubmit: (value: T) => Promise<void>,
  fieldFor: (detail: InvalidDetail) => string | null,
) {
  const ref = useRef<HTMLFormElement>(null);
  const submitting = useRef(false);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  const [unplacedReason, setUnplacedReason] = useState<string | null>(null);
  useFocusFirstInvalid(ref, failure);

  function clearFields(matches: (field: string) => boolean) {
    setFailure((current) => {
      const entries = Object.entries(current.fields);
      const remaining = entries.filter(([field]) => !matches(field));
      return remaining.length === entries.length ? current : { ...current, fields: Object.fromEntries(remaining) };
    });
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current) return;
    const fields: Fields = {};
    const value = read(fields);
    setUnplacedReason(null);
    if (Object.keys(fields).length > 0) {
      setFailure({ fields, form: null });
      return;
    }

    submitting.current = true;
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      await onSubmit(value);
    } catch (caught) {
      const failed = failureOf(caught, (field) => fieldFor({ position: null, line: null, field, reason: "" }) !== null);
      const detail = failed.form !== null ? invalidOf(failed.form) : null;
      const field = detail === null ? null : fieldFor(detail);
      if (detail !== null && field !== null) {
        setFailure({ fields: { [field]: reasonText(detail.reason) }, form: null });
      } else {
        setFailure(failed);
        if (detail !== null) setUnplacedReason(reasonText(detail.reason));
      }
    } finally {
      submitting.current = false;
      setSending(false);
    }
  }

  return { formProps: { ref, onSubmit: submit, noValidate: true }, failure, unplacedReason, sending, clearFields };
}
