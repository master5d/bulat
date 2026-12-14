import "fake-indexeddb/auto";
import { IDBFactory } from "fake-indexeddb";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router";

import { ApiError, errorText } from "../api/client";
import { t, tp } from "../i18n/t";
import { stubFetch } from "../test/fetch-stub";
import { openWorkerDb, promisifyRequest, waitTx } from "./db";
import { pending, resetBackoff } from "./queue";
import { setDeviceToken } from "./device-session";
import { cachedGet } from "./offline-cache";
import { startTimer } from "./timers";
import WorkerApp from "./worker-app";
import { useFlush } from "./use-flush";
import { WorkerShell } from "./worker-shell";

describe("offline worker", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    const idb = new IDBFactory();
    globalThis.indexedDB = idb;
    window.indexedDB = idb;
  });

  it("online sends at once despite backoff", async () => {
    setDeviceToken("worker", "worker-token");
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
    const now = Date.now();
    const db = await openWorkerDb();
    const tx = db.transaction("queue", "readwrite");
    tx.objectStore("queue").put({ id: "entry-1", channel: "worker", owner: "worker:w-1", path: "/worker/time-entries", body: { id: "entry-1" }, createdAt: now - 1, attempts: 3, nextAt: now + 300_000 });
    await new Promise<void>((resolve, reject) => { tx.oncomplete = () => resolve(); tx.onerror = () => reject(tx.error); });
    db.close();
    let posts = 0;
    stubFetch({ "POST /worker/time-entries": () => { posts++; return { status: 201, body: { id: "entry-1" } }; } });
    function FlushShell() {
      const status = useFlush("worker:w-1", "worker");
      return <WorkerShell title="test" status={status}>{status && <span>{status.pending === 0 ? t("worker.queue.synced") : "pending"}</span>}</WorkerShell>;
    }
    render(<FlushShell />);
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(posts).toBe(0);
    window.dispatchEvent(new Event("online"));
    await vi.waitFor(async () => {
      expect(posts).toBe(1);
      expect(await pending("worker:w-1")).toHaveLength(0);
      expect(screen.getAllByText(t("worker.queue.synced")).length).toBeGreaterThan(0);
    });
  });

  it("resetBackoff changes only matching delayed items", async () => {
    const now = Date.now();
    const db = await openWorkerDb();
    const tx = db.transaction("queue", "readwrite");
    tx.objectStore("queue").put({ id: "match", channel: "worker", owner: "worker:w-1", path: "/worker/time-entries", body: {}, createdAt: now, attempts: 2, nextAt: now + 1000 });
    tx.objectStore("queue").put({ id: "other", channel: "tablet", owner: "worker:w-1", path: "/worker/time-entries", body: {}, createdAt: now, attempts: 2, nextAt: now + 1000 });
    await new Promise<void>((resolve, reject) => { tx.oncomplete = () => resolve(); tx.onerror = () => reject(tx.error); });
    db.close();
    expect(await resetBackoff("worker:w-1", "worker", now)).toBe(1);
    expect((await pending("worker:w-1")).find((item) => item.id === "match")?.nextAt).toBe(now);
    expect((await pending("worker:w-1")).find((item) => item.id === "other")?.nextAt).toBe(now + 1000);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("cached get serves meta when offline", async () => {
    setDeviceToken("worker", "test-token");
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);

    const testPayload = { message: "hello" };
    stubFetch({
      "GET /worker/test": { status: 200, body: testPayload },
    });

    // 1. связь есть, fetch → 200 → {data, cached: false}, в meta запись с этим key
    const res1 = await cachedGet<{ message: string }>("worker", "/worker/test", "test-key");
    expect(res1).toEqual({ data: testPayload, cached: false });

    const db1 = await openWorkerDb();
    const tx1 = db1.transaction("meta", "readonly");
    const record1 = await promisifyRequest<{ key: string; value: unknown } | undefined>(
      tx1.objectStore("meta").get("test-key"),
    );
    db1.close();
    expect(record1?.value).toEqual(testPayload);

    // 2. navigator.onLine → false → {data, cached: true}, fetch не вызывался
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);

    const res2 = await cachedGet<{ message: string }>("worker", "/worker/test", "test-key");
    expect(res2).toEqual({ data: testPayload, cached: true });
    expect(fetchSpy).not.toHaveBeenCalled();

    // 3. связь есть, fetch отклоняется (TypeError) → {data, cached: true}
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("Network error")),
    );

    const res3 = await cachedGet<{ message: string }>("worker", "/worker/test", "test-key");
    expect(res3).toEqual({ data: testPayload, cached: true });

    // 4. связь есть, 401 → бросок ApiError со status: 401 (утверждать статус), записи в meta больше нет
    stubFetch({
      "GET /worker/test": { status: 401, body: { error: "unauthorized" } },
    });

    await expect(cachedGet("worker", "/worker/test", "test-key")).rejects.toMatchObject({
      status: 401,
    });

    const db4 = await openWorkerDb();
    const tx4 = db4.transaction("meta", "readonly");
    const record4 = await promisifyRequest(tx4.objectStore("meta").get("test-key"));
    db4.close();
    expect(record4).toBeUndefined();

    // 404 → брошена ApiError со status: 404, записи нет
    stubFetch({
      "GET /worker/test-404": { status: 200, body: { item: 404 } },
    });
    await cachedGet("worker", "/worker/test-404", "key-404");

    stubFetch({
      "GET /worker/test-404": { status: 404, body: { error: "not_found" } },
    });
    await expect(cachedGet("worker", "/worker/test-404", "key-404")).rejects.toMatchObject({
      status: 404,
    });
    const db404 = await openWorkerDb();
    const tx404 = db404.transaction("meta", "readonly");
    const record404 = await promisifyRequest(tx404.objectStore("meta").get("key-404"));
    db404.close();
    expect(record404).toBeUndefined();

    // 500 при записи в кэше → {data, cached: true}, запись та же; 500 без записи → брошена ApiError со status: 500
    stubFetch({
      "GET /worker/test-500": { status: 200, body: { item: 500 } },
    });
    await cachedGet("worker", "/worker/test-500", "key-500");

    stubFetch({
      "GET /worker/test-500": { status: 500, body: { error: "server_error" } },
    });
    const res500 = await cachedGet<{ item: number }>("worker", "/worker/test-500", "key-500");
    expect(res500).toEqual({ data: { item: 500 }, cached: true });

    const db500 = await openWorkerDb();
    const tx500 = db500.transaction("meta", "readonly");
    const record500 = await promisifyRequest<{ key: string; value: unknown } | undefined>(
      tx500.objectStore("meta").get("key-500"),
    );
    db500.close();
    expect(record500?.value).toEqual({ item: 500 });

    stubFetch({
      "GET /worker/test-500-nocache": { status: 500, body: { error: "server_error" } },
    });
    await expect(cachedGet("worker", "/worker/test-500-nocache", "key-500-nocache")).rejects.toMatchObject({
      status: 500,
    });

    // 200 с HTML-телом при записи в кэше → {data, cached: true}
    stubFetch({
      "GET /worker/test-html": { status: 200, text: "<html>portal login</html>" },
    });
    const resHtml = await cachedGet<{ item: number }>("worker", "/worker/test-html", "key-500");
    expect(resHtml).toEqual({ data: { item: 500 }, cached: true });

    // 403 → брошена ApiError со status: 403, запись не тронута
    stubFetch({
      "GET /worker/test-403": { status: 403, body: { error: "forbidden" } },
    });
    await expect(cachedGet("worker", "/worker/test-403", "key-500")).rejects.toMatchObject({
      status: 403,
    });
    const db403 = await openWorkerDb();
    const tx403 = db403.transaction("meta", "readonly");
    const record403 = await promisifyRequest<{ key: string; value: unknown } | undefined>(
      tx403.objectStore("meta").get("key-500"),
    );
    db403.close();
    expect(record403?.value).toEqual({ item: 500 });

    // 5. связи нет, записи под другим ключом нет → бросок ApiError с status: 0, code: "network_error"
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);

    await expect(cachedGet("worker", "/worker/test", "other-key")).rejects.toMatchObject({
      status: 0,
      code: "network_error",
    });
  });

  it("phone restart offline keeps timers and queue", async () => {
    // часть 1, связь есть
    setDeviceToken("worker", "worker-phone-token");
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);

    const testOrder = {
      id: "ord-1",
      number: "101",
      title: "Балка Б-1",
      status: "active",
      mass_t: "2.5",
      sections: [
        { section_id: "sec-1", name: "Заготовка", position: 1, unit: "шт", planned_quantity: "10", completed: false },
        { section_id: "sec-2", name: "Сборка", position: 2, unit: "шт", planned_quantity: "10", completed: false },
      ],
    };

    const meReply = {
      kind: "worker" as const,
      worker: {
        id: "w-1",
        full_name: "Иван Иванов",
        personnel_no: "00-001",
        section_id: "sec-1",
        scheme: "hourly",
      },
      tablet: null,
      today: "2026-11-23",
      timezone: "Europe/Moscow",
      sections: [
        { id: "sec-1", name: "Заготовка", position: 1 },
        { id: "sec-2", name: "Сборка", position: 2 },
      ],
    };

    stubFetch({
      "GET /worker/me": { status: 200, body: meReply },
      "GET /worker/orders": { status: 200, body: [testOrder] },
      "GET /worker/orders/ord-1": { status: 200, body: testOrder },
    });

    const { unmount } = render(
      <MemoryRouter initialEntries={["/w/"]}>
        <Routes>
          <Route path="/w/*" element={<WorkerApp />} />
        </Routes>
      </MemoryRouter>,
    );

    // Главная → список заказов. Клик по заказу → «Начал».
    const orderLink = await screen.findByText(/№ 101/);
    fireEvent.click(orderLink);

    const startBtn = await screen.findByRole("button", { name: t("worker.timer.start") });
    fireEvent.click(startBtn);

    // navigator.onLine → false → «Пауза» → в шапке tp("worker.queue.pending", 1).
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);

    const pauseBtn = await screen.findByRole("button", { name: t("worker.timer.pause") });
    fireEvent.click(pauseBtn);

    const pendingBadge = await screen.findByText(tp("worker.queue.pending", 1));
    expect(pendingBadge).toBeTruthy();

    // Размонтирование
    unmount();

    // часть 2, связи нет. fetch — новый vi.fn().
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);

    let navigateFn!: (to: string) => void;
    function RouteTracker() {
      const nav = useNavigate();
      navigateFn = nav;
      return null;
    }

    // Новый рендер по /w/
    render(
      <MemoryRouter initialEntries={["/w/"]}>
        <RouteTracker />
        <Routes>
          <Route path="/w/*" element={<WorkerApp />} />
        </Routes>
      </MemoryRouter>,
    );

    // - в шапке tp("worker.queue.pending", 1), t("auth.checking") нет;
    const offlinePendingBadge = await screen.findByText(tp("worker.queue.pending", 1));
    expect(offlinePendingBadge).toBeTruthy();
    expect(screen.queryByText(t("auth.checking"))).toBeNull();

    // - строка таймера — с номером заказа из кэша (№ 101), не с id;
    const timerRow = await screen.findByText("№ 101");
    expect(timerRow).toBeTruthy();
    expect(screen.queryByText("ord-1")).toBeNull();

    // - клик по таймеру → select показывает участок таймера, «Продолжить» доступна;
    fireEvent.click(timerRow);

    const select = (await screen.findByRole("combobox")) as HTMLSelectElement;
    expect(select.value).toBe("sec-1");

    const resumeBtn = (await screen.findByRole("button", {
      name: t("worker.timer.resume"),
    })) as HTMLButtonElement;
    expect(resumeBtn.disabled).toBe(false);

    // переход на /w/o/<id2> заказа, которого нет в кэше → текст t("worker.timer.order_offline"), кнопки «Начал» нет
    act(() => {
      navigateFn("/w/o/ord-2");
    });
    expect(await screen.findByText(t("worker.timer.order_offline"))).toBeTruthy();
    expect(screen.queryByRole("button", { name: t("worker.timer.start") })).toBeNull();

    // - fetch за всю часть 2 не вызывался.
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("device reads tell offline from errors", async () => {
    // Часть А — чужое me и повтор по online.
    setDeviceToken("worker", "worker-phone-token");
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);

    const tabletMeReply = {
      kind: "tablet" as const,
      worker: null,
      tablet: { id: "tab-1", label: "Планшет 1", section_id: "sec-1" },
      today: "2026-11-23",
      timezone: "Europe/Moscow",
      sections: [{ id: "sec-1", name: "Заготовка", position: 1 }],
    };

    const dbA = await openWorkerDb();
    const txA = dbA.transaction("meta", "readwrite");
    txA.objectStore("meta").put({ key: "me", value: tabletMeReply });
    await waitTx(txA);
    dbA.close();

    const { unmount: unmountA } = render(
      <MemoryRouter initialEntries={["/w/"]}>
        <Routes>
          <Route path="/w/*" element={<WorkerApp />} />
        </Routes>
      </MemoryRouter>,
    );

    // виден t("auth.checking"), значка очереди (role="status" с подписью очереди) нет
    expect(await screen.findByText(t("auth.checking"))).toBeTruthy();
    expect(screen.queryByRole("status")).toBeNull();

    // затем navigator.onLine → true, заглушки GET /worker/me (рабочий) и GET /worker/orders,
    // window.dispatchEvent(new Event("online")) → записан GET /worker/me, виден список заказов.
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);

    const workerMeReply = {
      kind: "worker" as const,
      worker: {
        id: "w-1",
        full_name: "Иван Иванов",
        personnel_no: "00-001",
        section_id: "sec-1",
        scheme: "hourly",
      },
      tablet: null,
      today: "2026-11-23",
      timezone: "Europe/Moscow",
      sections: [{ id: "sec-1", name: "Заготовка", position: 1 }],
    };

    const dummyOrder = {
      id: "ord-test",
      number: "555",
      title: "Тестовый заказ",
      status: "active",
      mass_t: "1.0",
      sections: [{ section_id: "sec-1", name: "Заготовка", position: 1, unit: "шт", planned_quantity: "5", completed: false }],
    };

    stubFetch({
      "GET /worker/me": { status: 200, body: workerMeReply },
      "GET /worker/orders": { status: 200, body: [dummyOrder] },
    });

    window.dispatchEvent(new Event("online"));

    // виден список заказов
    expect(await screen.findByText(/№ 555/)).toBeTruthy();

    // записан GET /worker/me
    const dbACheck = await openWorkerDb();
    const txACheck = dbACheck.transaction("meta", "readonly");
    const meRecord = await promisifyRequest<{ key: string; value: unknown } | undefined>(
      txACheck.objectStore("meta").get("me"),
    );
    dbACheck.close();
    expect(meRecord?.value).toEqual(workerMeReply);

    unmountA();

    // Часть Б — ошибка списка и номер удалённого заказа.
    const idbB = new IDBFactory();
    globalThis.indexedDB = idbB;
    window.indexedDB = idbB;

    setDeviceToken("worker", "worker-phone-token");
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);

    // в IndexedDB заранее таймер этого рабочего на заказ <id3> (через startTimer)
    await startTimer(
      {
        channel: "worker",
        owner: "worker:w-1",
        workerId: "w-1",
        orderId: "ord-3",
        sectionId: "sec-1",
      },
      Date.now() - 5000,
    );

    const calls = stubFetch({
      "GET /worker/me": { status: 200, body: workerMeReply },
      "GET /worker/orders": { status: 500, body: {} },
      "GET /worker/orders/ord-3": { status: 404, body: { error: "not_found" } },
    });

    // фальшивые таймеры vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] }) (без setImmediate)
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });

    render(
      <MemoryRouter initialEntries={["/w/"]}>
        <Routes>
          <Route path="/w/*" element={<WorkerApp />} />
        </Routes>
      </MemoryRouter>,
    );

    // связь есть, GET /worker/orders → {status: 500, body: {}} → role="alert" с errorText(new ApiError(500, "http_500", null)), текста t("worker.home.orders_offline") нет
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(errorText(new ApiError(500, "http_500", null)));
    expect(screen.queryByText(t("worker.home.orders_offline"))).toBeNull();

    // vi.advanceTimersByTime(3000) → GET /worker/orders/<id3> записан ровно один раз
    await act(async () => {
      vi.advanceTimersByTime(3000);
    });

    const ord3Calls = calls.filter((c) => c.key === "GET /worker/orders/ord-3");
    expect(ord3Calls).toHaveLength(1);
  });

  it("cached me is bound to the device token", async () => {
    setDeviceToken("worker", "token-a");
    stubFetch({ "GET /worker/me": { status: 200, body: { kind: "worker", id: "a" } } });
    await cachedGet("worker", "/worker/me", "me");

    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    const cached = await cachedGet("worker", "/worker/me", "me");
    expect(cached).toEqual({ data: { kind: "worker", id: "a" }, cached: true });

    setDeviceToken("worker", "token-b");
    await expect(cachedGet("worker", "/worker/me", "me")).rejects.toMatchObject({ status: 0 });
  });
});
