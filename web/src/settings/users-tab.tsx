import { Button } from "@desops/ui-kit/components/button";
import { CircleCheck, CircleMinus, LockKeyhole } from "lucide-react";
import { type FormEvent, useId, useRef, useState } from "react";

import { apiFetch, errorText } from "../api/client";
import { useApi } from "../api/use-api";
import { useAuth } from "../auth/auth-context";
import { Block, BlockFrame, ErrorLine } from "../components/block";
import { ConfirmDialog } from "../components/confirm-dialog";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/dialog";
import { asApiError, type Failure, failureOf, NO_FAILURE, useFocusFirstInvalid } from "../components/field-error";
import { FormField } from "../components/form-field";
import { Select } from "../components/select";
import { Table, type TableColumn } from "../components/table";
import { TextInput } from "../components/text-input";
import { hasKey, t } from "../i18n/t";

export type UserRow = {
  id: number;
  login: string;
  display_name: string;
  role: string;
  active: boolean;
  locked: boolean;
  created_at: string;
};

const ROLES = ["owner", "staff", "technologist"] as const;
const EMPTY = { login: "", display_name: "", role: "staff", password: "" };

function roleText(role: string): string {
  const key = `users.role.${role}`;
  return hasKey(key) ? t(key) : role;
}

function passwordError(password: string): string | undefined {
  const length = Array.from(password).length;
  return length < 12 || length > 256 ? t("users.password_range") : undefined;
}

function userFailure(caught: unknown, fields: readonly string[]): Failure {
  const failure = failureOf(caught, (path) => fields.includes(path));
  const error = failure.form;
  if (error === null) return failure;
  if (error.status === 422 && error.code === "invalid_password" && fields.includes("password")) {
    return { fields: { password: t("users.password_range") }, form: null };
  }
  if (fields.includes("login") && (
    (error.status === 409 && error.code === "login_taken") ||
    (error.status === 422 && error.code === "invalid_login")
  )) {
    return { fields: { login: errorText(error) }, form: null };
  }
  return failure;
}

function AddUserForm({ onSaved }: { onSaved: () => void }) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const busy = useRef(false);
  const [values, setValues] = useState(EMPTY);
  const [sending, setSending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy.current) return;
    setSaved(false);
    const fields: Record<string, string> = {};
    if (!/^[a-z0-9][a-z0-9._-]{1,63}$/.test(values.login)) fields.login = t("errors.invalid_login");
    if (!values.display_name.trim()) fields.display_name = t("field.missing");
    const invalidPassword = passwordError(values.password);
    if (invalidPassword) fields.password = invalidPassword;
    if (Object.keys(fields).length > 0) {
      setFailure({ fields, form: null });
      return;
    }
    busy.current = true;
    setSending(true);
    setFailure(NO_FAILURE);
    const request = apiFetch("/users", { method: "POST", json: values });
    // Clear the secret before awaiting the network, including on refusals.
    setValues((previous) => ({ ...previous, password: "" }));
    try {
      await request;
      setValues(EMPTY);
      setSaved(true);
      onSaved();
    } catch (caught) {
      setFailure(userFailure(caught, ["login", "display_name", "role", "password"]));
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  return (
    <BlockFrame title={t("users.add")}>
      <form ref={formRef} noValidate aria-label={t("users.add")} onSubmit={submit} className="flex min-w-0 flex-col gap-4">
        {failure.form !== null && <ErrorLine error={failure.form} />}
        <div className="grid min-w-0 grid-cols-1 gap-3 md:grid-cols-2">
          {(["login", "display_name"] as const).map((field) => (
            <FormField key={field} id={`${id}-${field}`} label={t(`users.${field}`)} error={failure.fields[field]}>
              {(aria) => <TextInput {...aria} type="text" className="min-w-0 w-full" disabled={sending} value={values[field]} onChange={(event) => {
                setSaved(false);
                setValues((previous) => ({ ...previous, [field]: event.target.value }));
              }} />}
            </FormField>
          ))}
          <FormField id={`${id}-role`} label={t("users.role")} error={failure.fields.role}>
            {(aria) => (
              <Select {...aria} disabled={sending} value={values.role} onChange={(event) => {
                setSaved(false);
                setValues((previous) => ({ ...previous, role: event.target.value }));
              }}>
                {ROLES.map((role) => <option key={role} value={role}>{roleText(role)}</option>)}
              </Select>
            )}
          </FormField>
          <FormField id={`${id}-password`} label={t("users.password")} error={failure.fields.password}>
            {(aria) => <TextInput {...aria} type="password" autoComplete="new-password" disabled={sending} value={values.password} onChange={(event) => {
              setSaved(false);
              setValues((previous) => ({ ...previous, password: event.target.value }));
            }} />}
          </FormField>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" disabled={sending}>{sending ? t("common.sending") : t("users.add")}</Button>
          {saved && <p role="status" className="text-sm text-text-primary">{t("users.added")}</p>}
        </div>
      </form>
    </BlockFrame>
  );
}

function PasswordDialog({ user, onClose, onSaved }: { user: UserRow; onClose: () => void; onSaved: () => void }) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const busy = useRef(false);
  const [password, setPassword] = useState("");
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  useFocusFirstInvalid(formRef, failure);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy.current) return;
    const invalidPassword = passwordError(password);
    if (invalidPassword) {
      setFailure({ fields: { password: invalidPassword }, form: null });
      return;
    }
    busy.current = true;
    setSending(true);
    setFailure(NO_FAILURE);
    const request = apiFetch(`/users/${encodeURIComponent(user.login)}/password`, { method: "PUT", json: { password } });
    setPassword("");
    try {
      await request;
      onSaved();
      onClose();
    } catch (caught) {
      setFailure(userFailure(caught, ["password"]));
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  return (
    <Dialog open onOpenChange={(next) => { if (!next && !busy.current) onClose(); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("users.change_password")}</DialogTitle>
          <DialogDescription>{user.login}</DialogDescription>
        </DialogHeader>
        <form ref={formRef} noValidate onSubmit={submit} className="flex min-w-0 flex-col gap-4">
          {failure.form !== null && <ErrorLine error={failure.form} />}
          <FormField id={`${id}-password`} label={t("users.password")} error={failure.fields.password}>
            {(aria) => <TextInput {...aria} type="password" autoComplete="new-password" disabled={sending} value={password} onChange={(event) => setPassword(event.target.value)} />}
          </FormField>
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" size="sm" variant="ghost" disabled={sending} onClick={onClose}>{t("users.cancel")}</Button>
            <Button type="submit" size="sm" disabled={sending}>{sending ? t("common.sending") : t("users.change_password")}</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function UsersTab() {
  const { me } = useAuth();
  const users = useApi<UserRow[]>("/users");
  const busy = useRef(false);
  const [passwordUser, setPasswordUser] = useState<UserRow | null>(null);
  const [deactivating, setDeactivating] = useState<UserRow | null>(null);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure>(NO_FAILURE);
  const [unlockFailure, setUnlockFailure] = useState<Failure>(NO_FAILURE);

  async function deactivate() {
    if (busy.current || !deactivating || !deactivating.active || deactivating.login === me?.login) return;
    busy.current = true;
    setSending(true);
    setFailure(NO_FAILURE);
    try {
      await apiFetch(`/users/${encodeURIComponent(deactivating.login)}/deactivate`, { method: "POST" });
      setDeactivating(null);
      users.reload();
    } catch (caught) {
      setFailure({ fields: {}, form: asApiError(caught) });
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  async function unlock(user: UserRow) {
    if (busy.current || !user.active || !user.locked) return;
    busy.current = true;
    setSending(true);
    setUnlockFailure(NO_FAILURE);
    try {
      await apiFetch(`/users/${encodeURIComponent(user.login)}/unlock`, { method: "POST" });
      users.reload();
    } catch (caught) {
      setUnlockFailure({ fields: {}, form: asApiError(caught) });
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  const columns: TableColumn[] = [
    { key: "login", label: t("users.login") },
    { key: "display_name", label: t("users.display_name") },
    { key: "role", label: t("users.role") },
    { key: "status", label: t("users.status") },
    { key: "actions", label: t("users.actions") },
  ];

  return (
    <div className="flex min-w-0 flex-col gap-4">
      {unlockFailure.form !== null && <ErrorLine error={unlockFailure.form} />}
      <Block title={t("users.title")} state={users} empty={(data) => data.length === 0} emptyText={t("users.empty")}>
        {(data) => {
          const sorted = [...data].sort((left, right) => left.login < right.login ? -1 : left.login > right.login ? 1 : 0);
          return <Table columns={columns} minWidth="min-w-max" rowKeys={sorted.map((user) => String(user.id))} rows={sorted.map((user) => {
            const status = !user.active ? "disabled" : user.locked ? "locked" : "active";
            const Icon = !user.active ? CircleMinus : user.locked ? LockKeyhole : CircleCheck;
            return {
              login: user.login,
              display_name: user.display_name,
              role: roleText(user.role),
              status: <span className="inline-flex items-center gap-1"><Icon aria-hidden="true" className="size-4 shrink-0" />{t(`users.status.${status}`)}</span>,
              actions: user.active && <div className="flex flex-wrap gap-1">
                <Button type="button" size="sm" variant="ghost" disabled={sending} onClick={() => setPasswordUser(user)}>{t("users.change_password")}</Button>
                {user.login !== me?.login && <Button type="button" size="sm" variant="ghost" disabled={sending || me === null} onClick={() => {
                  setFailure(NO_FAILURE);
                  setDeactivating(user);
                }}>{t("users.deactivate")}</Button>}
                {user.locked && <Button type="button" size="sm" variant="ghost" disabled={sending} onClick={() => void unlock(user)}>{t("users.unlock")}</Button>}
              </div>,
            };
          })} />;
        }}
      </Block>
      <AddUserForm onSaved={users.reload} />
      {passwordUser !== null && <PasswordDialog user={passwordUser} onClose={() => setPasswordUser(null)} onSaved={users.reload} />}
      <ConfirmDialog
        open={deactivating !== null}
        title={t("users.deactivate_title")}
        text={t("users.deactivate_warning", { login: deactivating?.login ?? "" })}
        confirm={t("users.deactivate")}
        keep={t("users.cancel")}
        danger
        sending={sending}
        error={failure.form}
        onConfirm={() => void deactivate()}
        onClose={() => { if (!busy.current) setDeactivating(null); }}
      />
    </div>
  );
}
