import { NavLink, Outlet } from "react-router";

import { apiFetch } from "../api/client";
import { useApi } from "../api/use-api";
import { type Role, useAuth } from "../auth/auth-context";
import { InShellContext, LogoutButton } from "../auth/require-role";
import { OFFICE } from "../auth/roles";
import { attachmentForm, type FeedbackAttachment, sendInSteps } from "../feedback/attachments";
import { FeedbackButton } from "../feedback/feedback-button";
import type { FeedbackBody } from "../feedback/feedback-dialog";
import { countText, FeedbackCountContext, type FeedbackRow, NEW_FEEDBACK_PATH } from "../feedback/feedback-page";
import type { MessageKey } from "../i18n/ru";
import { t } from "../i18n/t";
import { ShopDateProvider } from "./shop-date";

// An item with roles is shown only to them (its route refuses the others anyway); an item without roles — to everyone.
const NAV: { to: string; label: MessageKey; end: boolean; roles?: Role[] }[] = [
  { to: "/", label: "nav.morning", end: true },
  { to: "/deals", label: "nav.deals", end: false, roles: OFFICE },
  { to: "/orders", label: "nav.orders", end: false },
  // Keep the section active on the list and on /inquiries/:inquiryId.
  { to: "/inquiries", label: "nav.inquiries", end: false, roles: OFFICE },
  { to: "/tasks", label: "nav.tasks", end: false },
  { to: "/decisions", label: "nav.decisions", end: false },
  { to: "/money", label: "nav.money", end: false },
  { to: "/feedback", label: "nav.feedback", end: false, roles: ["owner"] },
  { to: "/settings", label: "nav.settings", end: false, roles: ["owner"] },
];

function shown(item: (typeof NAV)[number], role: Role | null): boolean {
  return item.roles === undefined || (role !== null && item.roles.includes(role));
}

function linkClass({ isActive }: { isActive: boolean }): string {
  const base = "flex h-8 items-center rounded-md px-3 text-sm";
  return isActive
    ? `${base} bg-accent font-medium text-text-primary`
    : `${base} text-text-secondary hover:bg-surface-variant hover:text-text-primary`;
}

// The cockpit sends a message straight away, then its files one by one. The ids come from the dialog, so a retry after
// any failed step sends the same message and the same files again (the server answers 200 to what it already has).
// A failure names its step, so the dialog renews the id of the message only when the message itself was refused.
async function sendOffice(body: FeedbackBody, files: FeedbackAttachment[]): Promise<void> {
  await sendInSteps(
    files,
    () => apiFetch<unknown>("/feedback", { method: "POST", json: body }),
    (file) => apiFetch<unknown>(`/feedback/${body.id}/files`, { method: "POST", body: attachmentForm(file) }),
  );
}

// The link to the owner's messages carries the count of new ones; the words of the count are for a screen reader.
function NavLabel({ label, count }: { label: MessageKey; count: number | null }) {
  if (count === null || count === 0) return <>{t(label)}</>;
  return (
    <>
      <span className="sr-only">{t("feedback.nav_count", { count: countText(count) })}</span>
      <span aria-hidden="true">{t(label)}</span>
      <span aria-hidden="true" className="ml-2 rounded-full bg-on-surface px-2 text-dense font-medium text-surface">
        {countText(count)}
      </span>
    </>
  );
}

export function AppShell() {
  const { me } = useAuth();
  const owner = me?.role === "owner";
  // Only the owner reads the list of new ones; it reads again with the read screens (focus, visibility, a timer).
  const fresh = useApi<FeedbackRow[]>(owner ? NEW_FEEDBACK_PATH : null, { refresh: true });
  const newCount = owner && fresh.data !== null ? fresh.data.length : null;
  return (
    <FeedbackCountContext.Provider value={fresh.reload}>
      <ShopDateProvider>
        <div className="min-h-screen bg-background text-text-primary">
          <header className="border-b border-surface-variant bg-surface">
            <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-4 px-4 py-2">
              <span className="text-sm font-semibold">{t("app.title")}</span>
              <nav aria-label={t("nav.label")} className="flex flex-wrap gap-1">
                {NAV.filter((item) => shown(item, me?.role ?? null)).map((item) => (
                  <NavLink key={item.to} to={item.to} end={item.end} className={linkClass}>
                    <NavLabel label={item.label} count={item.to === "/feedback" ? newCount : null} />
                  </NavLink>
                ))}
              </nav>
              <div className="ml-auto flex flex-wrap items-center gap-2">
                <span className="text-sm text-text-secondary">{t("auth.user", { login: me?.login ?? "" })}</span>
                <NavLink to="/password" className={linkClass}>
                  {t("auth.change_password.title")}
                </NavLink>
                <LogoutButton />
              </div>
            </div>
          </header>
          <main className="mx-auto max-w-7xl p-4">
            {/* A RequireRole under the shell draws its states bare: this main and the logout in the header are the page's. */}
            <InShellContext.Provider value={true}>
              <Outlet />
            </InShellContext.Provider>
          </main>
          {me !== null && <FeedbackButton app="office" draftKey={`office:${me.login ?? ""}`} send={sendOffice} />}
        </div>
      </ShopDateProvider>
    </FeedbackCountContext.Provider>
  );
}
