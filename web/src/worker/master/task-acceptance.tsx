import { Button } from "@desops/ui-kit/components/button";
import { useMemo } from "react";

import { useApi } from "../../api/use-api";
import { useAuth } from "../../auth/auth-context";
import { ErrorLine } from "../../components/block";
import { t } from "../../i18n/t";
import { AwaitingBlock } from "../../tasks/awaiting-block";
import { type TasksReply, tasksPath } from "../../tasks/tasks-api";

// "Ждут приёмки" of the master (plan 53): the submitted tasks of the section, the same block as in the cockpit.
// The master's own task as a worker is not here: he does not accept himself (the server refuses it too).
export function TaskAcceptance({ sectionId, today, onAccepted }: { sectionId: string; today: string | null; onAccepted?: () => void }) {
  const { me } = useAuth();
  const api = useApi<TasksReply>(today ? tasksPath(today, sectionId || null) : null, { refresh: true });
  const awaiting = useMemo(
    () => (api.data?.awaiting ?? []).filter((task) => me?.worker_id == null || task.worker_id !== me.worker_id),
    [api.data, me?.worker_id],
  );

  if (api.error) {
    return (
      <div className="flex flex-col gap-2">
        <ErrorLine error={api.error} />
        <Button type="button" size="sm" variant="outline" onClick={api.reload}>{t("block.retry")}</Button>
      </div>
    );
  }
  return <AwaitingBlock awaiting={awaiting} onChanged={() => { api.reload(); onAccepted?.(); }} />;
}
