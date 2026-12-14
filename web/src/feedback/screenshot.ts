import { domToBlob } from "modern-screenshot";

import { type FeedbackAttachment, toAttachment } from "./attachments";

const MAX_SHOT_BYTES = 2 * 1024 * 1024;

// A 1×1 transparent PNG: what a picture from another origin turns into. The snapshot makes no request outside.
const EMPTY_PNG =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=";

// The "Report" button and anything else marked data-feedback-exclude stays off the picture.
export function keepNode(node: Node): boolean {
  return !(node instanceof Element && node.hasAttribute("data-feedback-exclude"));
}

function maskColor(): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue("--color-text-primary").trim();
  return value === "" ? "var(--color-text-primary)" : value;
}

// Passwords and secrets (the QR of a badge) leave the clone as a solid block: no value, no children, no text.
export function maskClone(node: Node): void {
  if (!(node instanceof HTMLElement) && !(node instanceof SVGElement)) return;
  const password = node instanceof HTMLInputElement && node.type === "password";
  if (!password && !node.hasAttribute("data-feedback-mask")) return;
  if (node instanceof HTMLInputElement) {
    node.value = "";
    node.setAttribute("value", "");
  }
  node.replaceChildren();
  node.style.setProperty("background", maskColor());
  node.style.setProperty("color", "transparent");
}

// The library fetches pictures of our own origin as usual (false); any other address gets an empty picture.
export async function sameOriginOnly(url: string): Promise<string | false> {
  try {
    const parsed = new URL(url, location.href);
    if (parsed.protocol === "data:" || parsed.origin === location.origin) return false;
  } catch {
    // An address that does not parse is not ours either.
  }
  return EMPTY_PNG;
}

function two(n: number): string {
  return String(n).padStart(2, "0");
}

function shotName(now: Date): string {
  const date = `${now.getFullYear()}${two(now.getMonth() + 1)}${two(now.getDate())}`;
  const time = `${two(now.getHours())}${two(now.getMinutes())}${two(now.getSeconds())}`;
  return `screen-${date}-${time}.jpg`;
}

// The dialog lives in a Radix portal outside #root, so it is not on the picture. No browser permission is asked.
export async function captureScreen(root: HTMLElement = document.getElementById("root")!): Promise<FeedbackAttachment> {
  const options = {
    type: "image/jpeg",
    scale: Math.min(globalThis.devicePixelRatio || 1, 1.5),
    filter: keepNode,
    onCloneEachNode: maskClone,
    fetchFn: sameOriginOnly,
    // Web fonts and the @import of their stylesheets are fetched around fetchFn; without embedding there is no request
    // at all. The picture falls back to the fonts the browser already has.
    font: false as const,
  };
  let blob = await domToBlob(root, { ...options, quality: 0.8 });
  if (blob.size > MAX_SHOT_BYTES) blob = await domToBlob(root, { ...options, quality: 0.6 });
  return toAttachment(new File([blob], shotName(new Date()), { type: "image/jpeg" }));
}
