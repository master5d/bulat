import { fireEvent, render, screen } from "@testing-library/react";
import { lazy, Suspense } from "react";
import { afterEach, expect, test, vi } from "vitest";

import { t } from "../i18n/t";
import { RouteErrorBoundary } from "./route-error-boundary";

afterEach(() => vi.unstubAllGlobals());

test("lazy route failure shows reload", async () => {
  const reload = vi.fn();
  Object.defineProperty(window, "location", { configurable: true, value: { reload } });
  const Broken = lazy(() => Promise.reject(new Error("chunk")));
  vi.spyOn(console, "error").mockImplementation(() => {});

  render(
    <RouteErrorBoundary>
      <Suspense fallback={null}>
        <Broken />
      </Suspense>
    </RouteErrorBoundary>,
  );

  expect(await screen.findByText(t("app.chunk_failed"))).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: t("app.reload") }));
  expect(reload).toHaveBeenCalledTimes(1);
});
