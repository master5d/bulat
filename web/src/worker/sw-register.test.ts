import { afterEach, expect, test, vi } from "vitest";

import { registerWorkerSw } from "./sw-register";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("sw register reloads only after an update", async () => {
  vi.useFakeTimers();
  const reload = vi.fn();
  const update = vi.fn().mockResolvedValue(undefined);
  const addEventListener = vi.fn();
  const documentAddEventListener = vi.spyOn(document, "addEventListener");
  const register = vi.fn().mockResolvedValue({ update, addEventListener, waiting: null, installing: null });
  const serviceWorker = { controller: null as ServiceWorker | null, addEventListener, register };
  Object.defineProperty(window, "isSecureContext", { configurable: true, value: true });
  Object.defineProperty(window, "location", { configurable: true, value: { reload } });
  Object.defineProperty(navigator, "serviceWorker", { configurable: true, value: serviceWorker });

  registerWorkerSw(vi.fn());
  await Promise.resolve();
  await Promise.resolve();
  const controllerChange = addEventListener.mock.calls.find(([name]) => name === "controllerchange")?.[1];
  expect(controllerChange).toBeTypeOf("function");
  controllerChange();
  expect(reload).not.toHaveBeenCalled();

  serviceWorker.controller = {} as ServiceWorker;
  registerWorkerSw(vi.fn());
  await Promise.resolve();
  const updateControllerChange = addEventListener.mock.calls
    .filter(([name]) => name === "controllerchange")
    .at(-1)?.[1];
  updateControllerChange();
  updateControllerChange();
  expect(reload).toHaveBeenCalledTimes(1);

  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  const latestVisibility = documentAddEventListener.mock.calls
    .filter(([name]) => name === "visibilitychange")
    .at(-1)?.[1];
  expect(latestVisibility).toBeTypeOf("function");
  (latestVisibility as EventListener)(new Event("visibilitychange"));
  expect(update).toHaveBeenCalledTimes(1);

  register.mockRejectedValueOnce(new Error("no registration"));
  const error = vi.spyOn(console, "error").mockImplementation(() => {});
  vi.useRealTimers();
  registerWorkerSw(vi.fn());
  await new Promise((resolve) => setTimeout(resolve, 0));
  expect(error).toHaveBeenCalledWith("worker_sw_register_failed", expect.any(Error));
  error.mockRestore();
});
