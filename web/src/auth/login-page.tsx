import { Button } from "@desops/ui-kit/components/button";
import { Label } from "@desops/ui-kit/components/label";
import { type FormEvent, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";

import { ApiError } from "../api/client";
import { BlockFrame, ErrorLine } from "../components/block";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { useAuth } from "./auth-context";

// Only a local path is a valid return target; anything else (//host, scheme) returns to the start.
export function safeNext(next: string | null): string {
  return next !== null && next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/\\") ? next : "/";
}

export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [loginName, setLoginName] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(loginName, password);
      navigate(safeNext(params.get("next")), { replace: true });
    } catch (caught) {
      setError(caught instanceof ApiError ? caught : new ApiError(0, "unexpected_error", null));
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto mt-16 w-full max-w-sm px-4">
      <p className="mb-4 text-center text-sm text-text-secondary">{t("app.slogan")}</p>
      <BlockFrame title={t("auth.login_title")}>
        <form className="flex flex-col gap-3" onSubmit={submit}>
          <div className="flex flex-col gap-1">
            <Label htmlFor="login-name">{t("auth.login_label")}</Label>
            <TextInput
              id="login-name"
              name="login"
              autoComplete="username"
              required
              value={loginName}
              onChange={(event) => setLoginName(event.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="login-password">{t("auth.password_label")}</Label>
            <TextInput
              id="login-password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </div>
          {error !== null && <ErrorLine error={error} />}
          <Button type="submit" size="sm" disabled={busy}>
            {busy ? t("auth.submitting") : t("auth.submit")}
          </Button>
        </form>
      </BlockFrame>
    </main>
  );
}
