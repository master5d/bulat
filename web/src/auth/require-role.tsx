import { Button } from "@desops/ui-kit/components/button";
import { LogOut } from "lucide-react";
import { createContext, type ReactNode, useContext } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router";

import { ApiError } from "../api/client";
import { BlockFrame, ErrorLine } from "../components/block";
import { t } from "../i18n/t";
import { type Role, useAuth } from "./auth-context";

export type { Role } from "./auth-context";

// True under the shell: AppShell provides it around its Outlet. There the page already has its main and the logout
// button in the header, so RequireRole draws its states bare. The structure sets the rule: a nested route cannot forget
// a property and get a second main.
export const InShellContext = createContext(false);

export function LogoutButton() {
  const { logout } = useAuth();
  const navigate = useNavigate();
  return (
    <Button
      type="button"
      size="sm"
      variant="ghost"
      onClick={async () => {
        await logout();
        navigate("/login", { replace: true });
      }}
    >
      <LogOut aria-hidden="true" className="mr-1 size-4" />
      {t("auth.logout")}
    </Button>
  );
}

function Notice({ children }: { children: ReactNode }) {
  return (
    <main className="mx-auto mt-16 w-full max-w-md px-4">
      <BlockFrame title={t("app.title")}>{children}</BlockFrame>
    </main>
  );
}

export function RequireRole({ roles, children }: { roles: Role[]; children: ReactNode }) {
  const { hasToken, me, error, retry } = useAuth();
  const location = useLocation();
  const inShell = useContext(InShellContext);

  // Outside the shell a state stands alone: Notice gives it a main and a card, and a refusal carries the logout button.
  // Inside the shell the state is drawn as it is: the main and the logout are the shell's.
  function framed(state: ReactNode, withLogout = false) {
    if (inShell) return <>{state}</>;
    return (
      <Notice>
        {withLogout ? (
          <div className="flex flex-col items-start gap-3">
            {state}
            <LogoutButton />
          </div>
        ) : (
          state
        )}
      </Notice>
    );
  }

  if (!hasToken) {
    const next = encodeURIComponent(location.pathname + location.search);
    return <Navigate to={`/login?next=${next}`} replace />;
  }
  if (error !== null) {
    return framed(<ErrorLine error={error} onRetry={retry} />);
  }
  if (me === null) {
    return framed(
      <p role="status" className="text-sm text-text-secondary">
        {t("auth.checking")}
      </p>,
    );
  }
  if (me.role === "master") {
    if (!roles.includes("master")) {
      return framed(
        <>
          <p className="text-sm text-text-primary">{t("auth.master_stub")}</p>
          <Link
            to="/w/master"
            className="inline-flex min-h-touch items-center justify-center rounded border border-outline bg-surface-panel px-4 text-sm font-medium text-text-primary hover:bg-surface-subtle"
          >
            {t("auth.master_open")}
          </Link>
        </>,
        true,
      );
    }
  }
  if (me.role === null || !roles.includes(me.role)) {
    return framed(<ErrorLine error={new ApiError(403, "role_forbidden", null)} />, true);
  }
  return <>{children}</>;
}
