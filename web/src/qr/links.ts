export type WorkerLink =
  | { kind: "badge"; secret: string }
  | { kind: "order"; orderId: string };

const UUID_REGEX = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;
const BADGE_SECRET_REGEX = /^[A-Za-z0-9_-]{43}$/;

function normalizeOrigin(urlStr: string): string | null {
  try {
    const url = new URL(urlStr);
    if (url.protocol !== "http:" && url.protocol !== "https:") return null;
    return url.origin;
  } catch {
    return null;
  }
}

export function badgeLink(origin: string, secret: string): string {
  const base = origin.replace(/\/+$/, "");
  return `${base}/w/enter#b=${secret}`;
}

export function orderLink(origin: string, orderId: string): string {
  const base = origin.replace(/\/+$/, "");
  return `${base}/w/o/${orderId}`;
}

export function parseWorkerLink(text: string, origin: string): WorkerLink | null {
  const expectedOrigin = normalizeOrigin(origin);
  if (!expectedOrigin) return null;

  let url: URL;
  try {
    url = new URL(text);
  } catch {
    return null;
  }

  if (url.protocol !== "http:" && url.protocol !== "https:") {
    return null;
  }

  if (url.origin !== expectedOrigin) {
    return null;
  }

  // Order link: /w/o/<orderId>
  const orderPrefix = "/w/o/";
  if (url.pathname.startsWith(orderPrefix)) {
    const orderId = url.pathname.slice(orderPrefix.length);
    if (UUID_REGEX.test(orderId)) {
      if (url.href !== orderLink(expectedOrigin, orderId)) {
        return null;
      }
      return { kind: "order", orderId };
    }
    return null;
  }

  // Badge link: /w/enter#b=<secret>
  if (url.pathname === "/w/enter") {
    if (!url.hash.startsWith("#b=")) {
      return null;
    }
    const secret = url.hash.slice(3);
    if (BADGE_SECRET_REGEX.test(secret)) {
      if (url.href !== badgeLink(expectedOrigin, secret)) {
        return null;
      }
      return { kind: "badge", secret };
    }
    return null;
  }

  return null;
}
