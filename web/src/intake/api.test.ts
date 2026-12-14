import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { ApiError } from "../api/client";
import { stubFetch } from "../test/fetch-stub";
import { acceptIntake, cancelIntake, projectFileUrl, sendIntakeOps, uploadProject, useIntake } from "./api";

afterEach(() => vi.unstubAllGlobals());

test("no intake yet: no data and no error", async () => {
  stubFetch({ "GET /inquiries/i1/intake": { status: 404, body: { error: "not_found" } } });
  const { result } = renderHook(() => useIntake("i1"));
  await waitFor(() => expect(result.current.loading).toBe(false));
  expect(result.current.data).toBeNull();
  expect(result.current.error).toBeNull();
});

test("a 404 with another code stays an error", async () => {
  stubFetch({ "GET /inquiries/i1/intake": { status: 404, body: { error: "inquiry_not_found" } } });
  const { result } = renderHook(() => useIntake("i1"));
  await waitFor(() => expect(result.current.loading).toBe(false));
  expect(result.current.data).toBeNull();
  expect(result.current.error?.code).toBe("inquiry_not_found");
});

test("another failure stays an error", async () => {
  stubFetch({ "GET /inquiries/i1/intake": { status: 500, body: { error: "bulat_error" } } });
  const { result } = renderHook(() => useIntake("i1"));
  await waitFor(() => expect(result.current.loading).toBe(false));
  expect(result.current.error).toBeInstanceOf(ApiError);
  expect(result.current.error?.code).toBe("bulat_error");
});

test("the intake view is read", async () => {
  stubFetch({ "GET /inquiries/i1/intake": { status: 200, body: { id: "x1", status: "open", revision: 3 } } });
  const { result } = renderHook(() => useIntake("i1"));
  await waitFor(() => expect(result.current.data).not.toBeNull());
  expect(result.current.data?.revision).toBe(3);
  expect(result.current.error).toBeNull();
});

test("edits go as revision and ops in JSON", async () => {
  const calls = stubFetch({ "POST /inquiries/i1/intake/edits": { status: 200, body: { id: "x1", revision: 4 } } });
  const view = await sendIntakeOps("i1", 3, [{ op: "set_fields", row: "t1r1", fields: { steel: "" } }]);
  expect(view.revision).toBe(4);
  expect(JSON.parse(String(calls[0]?.init?.body))).toEqual({
    revision: 3,
    ops: [{ op: "set_fields", row: "t1r1", fields: { steel: "" } }],
  });
  expect(new Headers(calls[0]?.init?.headers).get("Content-Type")).toBe("application/json");
});

test("accept and cancel send the revisions", async () => {
  const calls = stubFetch({
    "POST /inquiries/i1/intake/accept": { status: 200, body: { parts: 12 } },
    "POST /inquiries/i1/intake/cancel": { status: 200, body: { id: "x1", status: "cancelled" } },
  });
  expect(await acceptIntake("i1", 3, 7)).toEqual({ parts: 12 });
  expect(JSON.parse(String(calls[0]?.init?.body))).toEqual({ revision: 3, inquiry_revision: 7 });
  expect((await cancelIntake("i1", 3)).status).toBe("cancelled");
  expect(JSON.parse(String(calls[1]?.init?.body))).toEqual({ revision: 3 });
});

test("upload over an open intake carries replace and revision", async () => {
  const calls = stubFetch({ "POST /inquiries/i1/project-files": { status: 201, body: { file_id: "f1", intake_id: "x2" } } });
  const file = new File(["%PDF-1.4"], "project.pdf", { type: "application/pdf" });
  expect(await uploadProject("i1", file, { revision: 3 })).toEqual({ file_id: "f1", intake_id: "x2" });
  const body = calls[0]?.init?.body as FormData;
  expect(body).toBeInstanceOf(FormData);
  expect((body.get("file") as File).name).toBe("project.pdf");
  expect(body.get("replace")).toBe("true");
  expect(body.get("revision")).toBe("3");
});

test("plain upload has no replace", async () => {
  const calls = stubFetch({ "POST /inquiries/i1/project-files": { status: 201, body: { file_id: "f1", intake_id: "x2" } } });
  await uploadProject("i1", new File(["%PDF-1.4"], "project.pdf"));
  const body = calls[0]?.init?.body as FormData;
  expect(body.get("file")).not.toBeNull();
  expect(body.has("replace")).toBe(false);
  expect(body.has("revision")).toBe(false);
});

test("the file link points at the page", () => {
  expect(projectFileUrl("i1", "f1")).toBe("/api/v1/inquiries/i1/project-files/f1");
  expect(projectFileUrl("i1", "f1", 4)).toBe("/api/v1/inquiries/i1/project-files/f1#page=4");
});
