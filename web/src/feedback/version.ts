import { apiRequest } from "../api/client";

// The build version the dialog shows next to the screen. The server stamps the record with its own version; the web
// reads /health once per page life, only when a dialog opens, and a failed read is retried at the next open.
let cached: Promise<string> | null = null;

export const UNKNOWN_VERSION = "unknown";

export function buildVersion(): Promise<string> {
  cached ??= apiRequest<{ version?: unknown }>("/health").then(
    (reply) => (typeof reply?.version === "string" && reply.version !== "" ? reply.version : UNKNOWN_VERSION),
    () => {
      cached = null;
      return UNKNOWN_VERSION;
    },
  );
  return cached;
}

// For tests: each case starts without a remembered version.
export function resetBuildVersion(): void {
  cached = null;
}
