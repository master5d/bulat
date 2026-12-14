import { Clock, LayoutGrid, LogOut } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, Navigate, Route, Routes } from "react-router";

import { useAuth } from "../auth/auth-context";
import { RequireRole } from "../auth/require-role";
import { BlockFrame } from "../components/block";
import { FeedbackButton } from "../feedback/feedback-button";
import type { FeedbackAttachment } from "../feedback/attachments";
import type { FeedbackBody } from "../feedback/feedback-dialog";
import { t } from "../i18n/t";
import { useDeviceKind, type DeviceKind } from "./device-session";
import { EnterPage } from "./enter-page";
import { HomePage } from "./home-page";
import { HoursPage } from "./hours-page";
import { registerWorkerSw } from "./sw-register";
import { KioskSessionProvider, TabletLogin, useKioskSession } from "./tablet-login";
import { TabletSetup } from "./tablet-setup";
import { MasterApp } from "./master/master-app";
import { TimerPage } from "./timer-page";
import { RejectedPage } from "./rejected-page";
import { useFlush } from "./use-flush";
import { useWorkerMe, WorkerMeProvider } from "./worker-me";
import { WorkerShell } from "./worker-shell";
import { errorText } from "../api/client";
import { setDeviceUnauthorizedHandler } from "./worker-client";
import { type Channel, enqueueAll, pending, rejectedItems } from "./queue";
import { tp } from "../i18n/t";

// The worker app sends feedback through the offline queue, like the time entries: the id of the dialog is the id of
// the queue item, so a repeat from the queue is the same message. Devices go to /worker/feedback, the master (a human
// with the office token) to /feedback. The attachments (plan 44) go into the queue in the same transaction, right
// behind the feedback, each under its own id, so offline they wait behind it and a repeat is the same file.
function queueFeedback(channel: Channel, owner: string) {
  return (body: FeedbackBody, files: FeedbackAttachment[]) => {
    const base = channel === "master" ? "/feedback" : "/worker/feedback";
    return enqueueAll(
      [
        { id: body.id, channel, owner, path: base, body },
        ...files.map((file) => ({
          id: file.id,
          channel,
          owner,
          path: `${base}/${body.id}/files` as const,
          body: { id: file.id, feedback_id: body.id, name: file.name, mime: file.mime, bytes: file.bytes },
        })),
      ],
      Date.now(),
    );
  };
}

// The master screens are behind RequireRole: the button shows only after sign-in, under the login of the master.
function MasterFeedback() {
  const { me } = useAuth();
  if (!me?.login) return null;
  const owner = `human:${me.login}`;
  return <FeedbackButton app="master" draftKey={owner} send={queueFeedback("master", owner)} queued />;
}

function HowToEnter() {
  return (
    <main className="mx-auto mt-16 w-full max-w-md px-4">
      <BlockFrame title={t("worker.how_to_enter")}>
        <div className="flex flex-col gap-4">
          <p className="text-sm text-text-secondary">
            {t("worker.how_to_enter_desc")}
          </p>
          <div className="flex flex-col gap-2">
            <Link
              to="/login?next=/w/tablet/setup"
              className="inline-flex min-h-touch items-center justify-center rounded border border-outline bg-surface-panel px-4 text-sm font-medium text-text-primary hover:bg-surface-subtle"
            >
              {t("worker.enter_tablet_setup")}
            </Link>
            <Link
              to="/login?next=/w/master"
              className="inline-flex min-h-touch items-center justify-center rounded border border-outline bg-surface-panel px-4 text-sm font-medium text-text-primary hover:bg-surface-subtle"
            >
              {t("worker.enter_master")}
            </Link>
          </div>
        </div>
      </BlockFrame>
    </main>
  );
}

interface WorkerNavProps {
  onLogout?: () => void;
}

function WorkerNav({ onLogout }: WorkerNavProps) {
  return (
    <div className="flex w-full items-center justify-around">
      <Link
        to="/w/"
        className="flex min-h-touch flex-1 items-center justify-center gap-2 text-sm font-medium text-text-primary hover:text-primary"
      >
        <LayoutGrid aria-hidden="true" className="size-5" />
        <span>{t("worker.nav.home")}</span>
      </Link>
      <Link
        to="/w/hours"
        className="flex min-h-touch flex-1 items-center justify-center gap-2 text-sm font-medium text-text-primary hover:text-primary"
      >
        <Clock aria-hidden="true" className="size-5" />
        <span>{t("worker.nav.hours")}</span>
      </Link>
      {onLogout && (
        <button
          type="button"
          onClick={onLogout}
          className="flex min-h-touch flex-1 items-center justify-center gap-2 text-sm font-medium text-text-primary hover:text-primary"
        >
          <LogOut aria-hidden="true" className="size-5" />
          <span>{t("worker.logout")}</span>
        </button>
      )}
    </div>
  );
}

function DeviceLostScreen({ kind, me }: { kind: DeviceKind; me: ReturnType<typeof useWorkerMe>["me"] }) {
  const [count, setCount] = useState(0);
  useEffect(() => {
    const owner = kind === "tablet" ? (me?.tablet ? `tablet:${me.tablet.id}` : null) : (me?.worker ? `worker:${me.worker.id}` : null);
    const prefix = kind === "tablet" ? "tablet:" : "worker:";
    void Promise.all([pending(owner ?? undefined), rejectedItems(owner ?? undefined)]).then(([queued, rejected]) => {
      const queuedForDevice = owner ? queued : queued.filter((item) => item.owner.startsWith(prefix));
      const rejectedForDevice = owner ? rejected : rejected.filter((item) => item.owner.startsWith(prefix));
      setCount(queuedForDevice.length + rejectedForDevice.length);
    });
  }, [kind, me]);
  return (
    <main className="mx-auto mt-16 w-full max-w-md px-4">
      <BlockFrame title={t("worker.device_lost.title")}>
        <div className="flex flex-col gap-4 text-sm text-text-secondary">
          <p>{t(kind === "tablet" ? "worker.device_lost.tablet" : "worker.device_lost.phone")}</p>
          {kind === "tablet" && <Link to="/login?next=/w/tablet/setup" className="text-primary underline">{t("worker.enter_tablet_setup")}</Link>}
          <p>{tp("worker.device_lost.pending", count)}</p>
        </div>
      </BlockFrame>
    </main>
  );
}

function MeErrorScreen({ error, reload }: { error: Parameters<typeof errorText>[0]; reload: () => Promise<void> }) {
  return (
    <main className="mx-auto mt-16 w-full max-w-md px-4">
      <BlockFrame title={t("worker.title")}>
        <div className="flex flex-col gap-4">
          <p className="text-sm text-text-secondary">{error.status === 0 ? t("worker.me_offline") : errorText(error)}</p>
          <button type="button" className="min-h-touch rounded border border-outline px-4" onClick={() => void reload()}>{t("worker.retry")}</button>
        </div>
      </BlockFrame>
    </main>
  );
}

function TabletDeviceBranch({ lost }: { lost: boolean }) {
  const { me, error, reload } = useWorkerMe();
  const { worker, summary, signOut } = useKioskSession();
  const [applyUpdate, setApplyUpdate] = useState<(() => void) | null>(null);

  useEffect(() => {
    registerWorkerSw((apply) => {
      setApplyUpdate(() => apply);
    });
  }, []);

  const owner = me?.tablet ? `tablet:${me.tablet.id}` : null;
  const queue = useFlush(owner, "tablet");

  if (lost) return <DeviceLostScreen kind="tablet" me={me} />;

  if (error && !me) return <MeErrorScreen error={error} reload={reload} />;

  if (!worker) {
    return (
      <Routes>
        <Route index element={<TabletLogin />} />
        <Route path="*" element={<Navigate to="/w/" replace />} />
      </Routes>
    );
  }

  const title = worker.full_name;

  if (!me || !owner) {
    return (
      <WorkerShell title={title} status={null} onUpdate={applyUpdate}>
        <p className="text-sm text-text-secondary">{t("auth.checking")}</p>
      </WorkerShell>
    );
  }

  return (
    <WorkerShell
      title={title}
      status={queue}
      nav={<WorkerNav onLogout={signOut} />}
      onUpdate={applyUpdate}
    >
      <Routes>
        <Route
          index
          element={
            <HomePage
              channel="tablet"
              owner={owner}
              workerId={worker.id}
              sectionFilter={me.tablet?.section_id}
              scheme={worker.scheme}
            />
          }
        />
        <Route
          path="o/:orderId"
          element={
            <TimerPage
              channel="tablet"
              owner={owner}
              workerId={worker.id}
              scheme={worker.scheme}
              tabletSectionId={me.tablet?.section_id}
            />
          }
        />
        <Route path="rejected" element={<RejectedPage owner={owner} workerId={worker.id} />} />
        <Route
          path="hours"
          element={
            <HoursPage
              channel="tablet"
              owner={owner}
              workerId={worker.id}
              pinSummary={summary}
            />
          }
        />
        <Route path="*" element={<Navigate to="/w/" replace />} />
      </Routes>
      {/* The draft belongs to the worker signed in at the tablet, not to the next one. */}
      <FeedbackButton app="worker" draftKey={`${owner}:${worker.id}`} send={queueFeedback("tablet", owner)} queued />
    </WorkerShell>
  );
}

function PhoneDeviceBranch({ lost }: { lost: boolean }) {
  const { me, error, reload } = useWorkerMe();
  const [applyUpdate, setApplyUpdate] = useState<(() => void) | null>(null);

  useEffect(() => {
    registerWorkerSw((apply) => {
      setApplyUpdate(() => apply);
    });
  }, []);

  const owner = me?.worker ? `worker:${me.worker.id}` : null;
  const queue = useFlush(owner, "worker");
  const worker = me?.worker ?? null;

  const title = t("worker.title");

  if (lost) return <DeviceLostScreen kind="worker" me={me} />;

  if (error && !me) return <MeErrorScreen error={error} reload={reload} />;

  if (!worker || !me || !owner) {
    return (
      <WorkerShell title={title} status={null} onUpdate={applyUpdate}>
        <p className="text-sm text-text-secondary">{t("auth.checking")}</p>
      </WorkerShell>
    );
  }

  return (
    <WorkerShell
      title={title}
      status={queue}
      nav={<WorkerNav />}
      onUpdate={applyUpdate}
    >
      <Routes>
        <Route
          index
          element={
            <HomePage
              channel="worker"
              owner={owner}
              workerId={worker.id}
              scheme={worker.scheme}
            />
          }
        />
        <Route
          path="o/:orderId"
          element={
            <TimerPage
              channel="worker"
              owner={owner}
              workerId={worker.id}
              scheme={worker.scheme}
              workerSectionId={worker.section_id}
            />
          }
        />
        <Route path="rejected" element={<RejectedPage owner={owner} workerId={worker.id} />} />
        <Route
          path="hours"
          element={
            <HoursPage
              channel="worker"
              owner={owner}
              workerId={worker.id}
            />
          }
        />
        <Route path="*" element={<Navigate to="/w/" replace />} />
      </Routes>
      <FeedbackButton app="worker" draftKey={owner} send={queueFeedback("worker", owner)} queued />
    </WorkerShell>
  );
}

function NoDeviceBranch() {
  return (
    <Routes>
      <Route index element={<HowToEnter />} />
      <Route path="*" element={<Navigate to="/w/" replace />} />
    </Routes>
  );
}

export default function WorkerApp() {
  const [lost, setLost] = useState<DeviceKind | null>(null);
  const deviceKind = useDeviceKind();
  const activeKind = deviceKind ?? lost;

  useEffect(() => {
    setDeviceUnauthorizedHandler((kind) => setLost(kind));
    return () => setDeviceUnauthorizedHandler(() => {});
  }, []);

  return (
    <Routes>
      <Route path="enter" element={<EnterPage />} />
      <Route
        path="tablet/setup"
        element={
          <RequireRole roles={["owner", "master"]}>
            <TabletSetup />
          </RequireRole>
        }
      />
      <Route
        path="master/*"
        element={
          <RequireRole roles={["owner", "master"]}>
            <MasterApp />
            <MasterFeedback />
          </RequireRole>
        }
      />
      <Route
        path="*"
        element={
          activeKind === null ? (
            <NoDeviceBranch />
          ) : activeKind === "tablet" ? (
            <WorkerMeProvider kind="tablet">
              <KioskSessionProvider>
                <TabletDeviceBranch lost={lost === "tablet"} />
              </KioskSessionProvider>
            </WorkerMeProvider>
          ) : (
            <WorkerMeProvider kind="worker">
              <PhoneDeviceBranch lost={lost === "worker"} />
            </WorkerMeProvider>
          )
        }
      />
    </Routes>
  );
}
