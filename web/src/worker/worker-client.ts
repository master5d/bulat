import { ApiError, apiFetch, apiRequest, type ApiRequestInit } from "../api/client";
import {
  clearDeviceToken,
  type DeviceKind,
  getDeviceToken,
} from "./device-session";
import { type Channel, isFileItem, type QueueItem, type Sender, taskAction } from "./queue";

// The multipart body of a queued attachment (plan 44): its id and the bytes as a file under its name and type.
function fileForm(body: Record<string, unknown>): FormData {
  const form = new FormData();
  form.append("id", String(body.id));
  const mime = typeof body.mime === "string" ? body.mime : "application/octet-stream";
  form.append("file", new Blob([body.bytes as ArrayBuffer], { type: mime }), String(body.name));
  return form;
}

let deviceUnauthorizedHandler: (kind: DeviceKind) => void = () => {};

export function setDeviceUnauthorizedHandler(fn: (kind: DeviceKind) => void): void {
  deviceUnauthorizedHandler = fn;
}

export async function workerFetch<T>(
  kind: DeviceKind,
  path: string,
  init: ApiRequestInit = {},
): Promise<T> {
  return apiRequest<T>(path, init, {
    token: getDeviceToken(kind),
    onUnauthorized: () => {
      clearDeviceToken(kind);
      deviceUnauthorizedHandler(kind);
    },
  });
}

export function makeSender(channel: Channel): Sender {
  return async (item: QueueItem): Promise<{ status: number; code: string | null }> => {
    let responseStatus = 0;
    try {
      const onResponse = (res: Response) => {
        responseStatus = res.status;
      };
      const init: ApiRequestInit = isFileItem(item)
        ? { method: "POST", body: fileForm(item.body), onResponse }
        : { method: "POST", json: item.body, onResponse };
      let data: unknown;
      if (channel === "worker" || channel === "tablet") {
        data = await workerFetch<unknown>(channel, item.path, init);
      } else {
        data = await apiFetch<unknown>(item.path, init);
      }
      if (
        (responseStatus === 200 || responseStatus === 201) &&
        data !== null &&
        typeof data === "object" &&
        (data as { id?: unknown }).id === (taskAction(item.path)?.taskId ?? item.body.id)
      ) {
        return { status: responseStatus, code: null };
      }
      return { status: 0, code: null };
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        if (err.code === "network_error") {
          return { status: 0, code: null };
        }
        return { status: err.status, code: err.code };
      }
      return { status: 0, code: null };
    }
  };
}
