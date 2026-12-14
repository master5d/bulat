import { Button } from "@desops/ui-kit/components/button";
import { type FormEvent, useId, useRef, useState } from "react";

import { ApiError, apiFetch, errorText } from "../api/client";
import { BlockFrame, ErrorLine } from "../components/block";
import { asApiError, type Failure, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";

const FIELDS = ["current_password", "new_password", "repeat"] as const;

export function ChangePasswordPage() {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const sendingRef = useRef(false);
  const [sending, setSending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sendingRef.current) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    const current = String(data.get("current_password") ?? "");
    const next = String(data.get("new_password") ?? "");
    const repeat = String(data.get("repeat") ?? "");
    const fields: Record<string, string> = {};
    if (current === "") fields.current_password = t("field.missing");
    const length = Array.from(next).length;
    if (length < 12 || length > 256) fields.new_password = t("auth.change_password.length");
    if (repeat !== next) fields.repeat = t("auth.change_password.mismatch");
    setSaved(false);
    setFailure({ fields, form: null });
    if (Object.keys(fields).length > 0) return;

    sendingRef.current = true;
    setSending(true);
    // Passwords live only in native controls until sending; neither errors nor React state retain them.
    form.reset();
    try {
      await apiFetch<void>("/auth/password", {
        method: "PUT",
        json: { current_password: current, new_password: next },
      });
      setSaved(true);
    } catch (caught) {
      const error = asApiError(caught);
      if (error.status === 401 && error.code === "invalid_credentials") {
        setFailure({ fields: { current_password: t("auth.change_password.invalid_current") }, form: null });
      } else if (error.status === 422 && (error.code === "same_password" || error.code === "invalid_password")) {
        setFailure({
          fields: {
            new_password: error.code === "same_password" ? errorText(error) : t("auth.change_password.length"),
          },
          form: null,
        });
      } else {
        setFailure({ fields: {}, form: new ApiError(error.status, error.code, null) });
      }
    } finally {
      sendingRef.current = false;
      setSending(false);
    }
  }

  return (
    <div className="w-full max-w-sm">
      <BlockFrame title={t("auth.change_password.title")}>
        <form
          ref={formRef}
          noValidate
          aria-label={t("auth.change_password.title")}
          className="flex flex-col gap-3"
          onSubmit={submit}
          onChange={() => {
            setSaved(false);
            setFailure(NO_FAILURE);
          }}
        >
          {failure.form !== null && <ErrorLine error={failure.form} />}
          {FIELDS.map((field) => (
            <FormField
              key={field}
              id={`${id}-${field}`}
              label={t(`auth.change_password.${field}`)}
              error={failure.fields[field]}
            >
              {(aria) => (
                <TextInput
                  {...aria}
                  name={field}
                  type="password"
                  autoComplete={field === "current_password" ? "current-password" : "new-password"}
                  required
                  disabled={sending}
                />
              )}
            </FormField>
          ))}
          <Button type="submit" size="sm" disabled={sending}>
            {sending ? t("auth.change_password.sending") : t("auth.change_password.title")}
          </Button>
          {saved && <p role="status" className="text-sm text-text-primary">{t("auth.change_password.saved")}</p>}
        </form>
      </BlockFrame>
    </div>
  );
}
