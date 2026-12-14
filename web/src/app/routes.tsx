import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router";

import { ChangePasswordPage } from "../auth/change-password-page";
import { LoginPage } from "../auth/login-page";
import { RequireRole } from "../auth/require-role";
import { OFFICE } from "../auth/roles";
import { DealsPage } from "../deals/deals-page";
import { DecisionsPage } from "../decisions/decisions-page";
import { FeedbackPage } from "../feedback/feedback-page";
import { InquiriesPage } from "../inquiries/inquiries-page";
import { InquiryCardPage } from "../inquiries/inquiry-card";
import { IntakePage } from "../intake/intake-page";
import { MoneyPage } from "../money/money-page";
import { MorningPage } from "../morning/morning-page";
import { OrderCard } from "../orders/order-card";
import { OrderCreatePage } from "../orders/order-create-page";
import { OrderEdit } from "../orders/order-edit";
import { OrdersPage } from "../orders/orders-page";
import { SettingsPage } from "../settings/settings-page";
import { TasksPage } from "../tasks/tasks-page";
import { TasksReportPage } from "../tasks/tasks-report-page";
import { AppShell } from "./app-shell";
import { RouteErrorBoundary } from "./route-error-boundary";

const WorkerApp = lazy(() => import("../worker/worker-app"));
const RouteSheet = lazy(() => import("../orders/route-sheet"));
const BadgePrintPage = lazy(() =>
  import("../credentials/badge-print").then((m) => ({ default: m.BadgePrintPage })),
);

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        path="password"
        element={
          <RequireRole roles={OFFICE}>
            <AppShell />
          </RequireRole>
        }
      >
        <Route index element={<ChangePasswordPage />} />
      </Route>
      <Route
        path="/w/*"
        element={
          <RouteErrorBoundary><Suspense fallback={null}><WorkerApp /></Suspense></RouteErrorBoundary>
        }
      />
      <Route
        element={
          <RequireRole roles={OFFICE}>
            <AppShell />
          </RequireRole>
        }
      >
        <Route index element={<MorningPage />} />
        <Route path="deals" element={<DealsPage />} />
        <Route path="orders" element={<OrdersPage />} />
        <Route path="tasks" element={<TasksPage />} />
        <Route path="tasks/report" element={<TasksReportPage />} />
        <Route path="orders/new" element={<OrderCreatePage />} />
        <Route path="orders/:orderId" element={<OrderCard />} />
        <Route path="orders/:orderId/edit" element={<OrderEdit />} />
        <Route
          path="orders/:orderId/route-sheet"
          element={
            <RouteErrorBoundary><Suspense fallback={null}><RouteSheet /></Suspense></RouteErrorBoundary>
          }
        />
        <Route path="inquiries" element={<InquiriesPage />} />
        <Route path="inquiries/:inquiryId" element={<InquiryCardPage />} />
        <Route path="inquiries/:inquiryId/intake" element={<IntakePage />} />
        <Route path="decisions" element={<DecisionsPage />} />
        <Route path="money" element={<MoneyPage />} />
        {/* The settings are the owner's: staff gets the role refusal in words, and no read of the page leaves. */}
        <Route
          path="settings"
          element={
            <RequireRole roles={["owner"]}>
              <SettingsPage />
            </RequireRole>
          }
        />
        {/* The messages from every screen are the owner's: staff gets the role refusal, and no read of the list leaves. */}
        <Route
          path="feedback"
          element={
            <RequireRole roles={["owner"]}>
              <FeedbackPage />
            </RequireRole>
          }
        />
        <Route
          path="settings/badge"
          element={
            <RequireRole roles={["owner"]}>
              <RouteErrorBoundary><Suspense fallback={null}><BadgePrintPage /></Suspense></RouteErrorBoundary>
            </RequireRole>
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
