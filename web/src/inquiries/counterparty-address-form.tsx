import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, type MouseEvent, useId, useRef, useState } from "react";

import { ApiError, apiFetch, errorText } from "../api/client";
import { ErrorLine } from "../components/block";
import { type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";

function addressFailure(caught: unknown): Failure {
  const failure = failureOf(caught, (path) => path === "address");
  const error = failure.form;
  if (error?.status !== 422 || error.code !== "requisites_invalid") return failure;
  if (error.detail === null || typeof error.detail !== "object") return failure;
  const { field, reason } = error.detail as { field?: unknown; reason?: unknown };
  if (field !== "address") return failure;
  const message = reason === "too_long"
    ? errorText(new ApiError(error.status, "too_long", error.detail))
    : t("field.invalid");
  return { fields: { address: message }, form: null };
}

// A fast response can finish before the second click of the same double-click.
function stopRepeatedClick(event: MouseEvent<HTMLButtonElement>) {
  if (event.detail > 1) event.preventDefault();
}

export function CounterpartyAddressForm({ counterpartyId, onSaved }: {
  counterpartyId: string;
  onSaved: () => void;
}) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const busy = useRef(false);
  const [value, setValue] = useState("");
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy.current) return;
    const address = value.trim();
    if (address === "" || address.length > 255) {
      setFailure({
        fields: { address: t(address === "" ? "field.missing" : "offer.counterparty_address.too_long") },
        form: null,
      });
      return;
    }
    busy.current = true;
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      await apiFetch(`/counterparties/${encodeURIComponent(counterpartyId)}/requisites`, {
        method: "PUT", json: { address },
      });
      onSaved();
    } catch (caught) {
      setFailure(addressFailure(caught));
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  return (
    <form ref={formRef} noValidate aria-label={t("offer.counterparty_address.label")}
      onSubmit={submit} className="flex min-w-0 flex-col gap-3">
      {failure.form !== null && <ErrorLine error={failure.form} />}
      <FormField id={id} label={t("offer.counterparty_address.label")}
        hint={t("offer.counterparty_address.hint")} error={failure.fields.address}>
        {(aria) => <div className="flex min-w-0 flex-col gap-2 sm:flex-row sm:items-end">
          <TextInput {...aria} required disabled={sending} className="min-w-0 w-full sm:flex-1"
            value={value} onChange={(event) => setValue(event.target.value)} />
          <Button type="submit" size="sm" disabled={sending} className="shrink-0"
            onClick={stopRepeatedClick}>
            {t(sending ? "editor.saving" : "offer.counterparty_address.save")}
          </Button>
        </div>}
      </FormField>
    </form>
  );
}
