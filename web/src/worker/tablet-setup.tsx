import { Button } from "@desops/ui-kit/components/button";
import { Label } from "@desops/ui-kit/components/label";
import { useState } from "react";
import { useNavigate } from "react-router";

import { ApiError, apiFetch, errorText } from "../api/client";
import { useAuth } from "../auth/auth-context";
import { useApi } from "../api/use-api";
import { BlockFrame } from "../components/block";
import { TextInput } from "../components/text-input";
import { t } from "../i18n/t";
import { clearDeviceToken, setDeviceToken } from "./device-session";
import { rekeyOwners } from "./queue";

export function TabletSetup() {
  const { me, logout } = useAuth();
  const navigate = useNavigate();

  const [label, setLabel] = useState(() => t("worker.tablet_label_default"));
  const [sectionId, setSectionId] = useState(me?.section_id ?? "");
  const [error, setError] = useState<ApiError | null>(null);
  const [saving, setSaving] = useState(false);
  const sectionsApi = useApi<Array<{ id: string; name: string; position: number }>>(
    me?.role === "owner" && !me.section_id ? "/sections" : null,
  );

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);

    try {
      const reply = await apiFetch<{
        token: string;
        tablet: { id: string; section_id: string; label: string };
      }>("/tablets", {
        method: "POST",
        json: {
          label: label.trim(),
          section_id: (me?.role === "master" ? me.section_id : sectionId) || me?.section_id,
        },
      });

      setDeviceToken("tablet", reply.token);
      clearDeviceToken("worker");
      const rekey = rekeyOwners("tablet:", `tablet:${reply.tablet.id}`);
      // Router navigation is a deferred handoff, while the logout update is urgent.
      // Without yielding, RequireRole can render the old setup address and redirect to /login.
      // The second navigate returns to /w/ if that redirect still occurs.
      navigate("/w/", { replace: true, flushSync: true });
      await new Promise<void>((resolve) => setTimeout(resolve, 0));
      await logout();
      navigate("/w/", { replace: true, flushSync: true });
      await rekey;
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        setError(err);
      } else {
        setError(new ApiError(0, "network_error", null));
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    <main className="mx-auto mt-16 w-full max-w-md px-4">
      <BlockFrame title={t("worker.tablet_setup_title")}>
        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          {error && (
            <div role="alert" className="text-sm text-status-critical">
              {errorText(error)}
            </div>
          )}

          <div className="flex flex-col gap-1.5">
            <Label htmlFor="tablet-label">{t("worker.tablet_label")}</Label>
            <TextInput
              id="tablet-label"
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              required
              disabled={saving}
            />
          </div>

          {me?.role === "owner" && !me.section_id && (
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="tablet-section">{t("worker.tablet_section")}</Label>
              <select
                id="tablet-section"
                value={sectionId}
                onChange={(e) => setSectionId(e.target.value)}
                required
                disabled={saving}
                className="min-h-touch rounded-md border border-outline bg-surface-panel px-3 text-text-primary"
              >
                <option value="">{t("worker.tablet_section_choose")}</option>
                {(sectionsApi.data ?? []).map((section) => (
                  <option key={section.id} value={section.id}>{section.name}</option>
                ))}
              </select>
            </div>
          )}

          <Button type="submit" disabled={saving || (me?.role === "owner" && !me.section_id && !sectionId)}>
            {t("worker.tablet_submit")}
          </Button>
        </form>
      </BlockFrame>
    </main>
  );
}
