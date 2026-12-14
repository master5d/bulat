import { useSyncExternalStore } from "react";

export type DeviceKind = "worker" | "tablet";

export const DEVICE_EVENT = "bulat-device";

export const WORKER_KEY = "bulat.worker";
export const TABLET_KEY = "bulat.tablet";

function keyFor(kind: DeviceKind): string {
  return kind === "worker" ? WORKER_KEY : TABLET_KEY;
}

function sidKeyFor(kind: DeviceKind): string {
  return `${keyFor(kind)}.sid`;
}

export function getDeviceToken(kind: DeviceKind): string | null {
  return localStorage.getItem(keyFor(kind));
}

export function setDeviceToken(kind: DeviceKind, token: string): void {
  localStorage.setItem(keyFor(kind), token);
  localStorage.setItem(sidKeyFor(kind), crypto.randomUUID());
  if (typeof window !== "undefined" && typeof window.dispatchEvent === "function") {
    window.dispatchEvent(new Event(DEVICE_EVENT));
  }
}

export function clearDeviceToken(kind: DeviceKind): void {
  localStorage.removeItem(keyFor(kind));
  localStorage.removeItem(sidKeyFor(kind));
  if (typeof window !== "undefined" && typeof window.dispatchEvent === "function") {
    window.dispatchEvent(new Event(DEVICE_EVENT));
  }
}

export function getDeviceSid(kind: DeviceKind): string | null {
  return localStorage.getItem(sidKeyFor(kind));
}

function deviceSnapshot(): DeviceKind | null {
  if (getDeviceToken("tablet")) return "tablet";
  if (getDeviceToken("worker")) return "worker";
  return null;
}

function subscribe(onStoreChange: () => void): () => void {
  if (typeof window === "undefined") return () => {};
  window.addEventListener(DEVICE_EVENT, onStoreChange);
  window.addEventListener("storage", onStoreChange);
  return () => {
    window.removeEventListener(DEVICE_EVENT, onStoreChange);
    window.removeEventListener("storage", onStoreChange);
  };
}

export function useDeviceKind(): DeviceKind | null {
  return useSyncExternalStore(subscribe, deviceSnapshot, () => null);
}
