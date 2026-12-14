// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";

import { ApiError, errorText } from "../../api/client";
import { ru } from "../../i18n/ru";

const coreRoot = fileURLToPath(new URL("../../../../src/bulat", import.meta.url));
// A code starts with a letter and may carry digits (never_above_stage_1); bank_code="00…" and the like are not codes.
const CODE_PATTERNS = [
  /code = "([a-z][a-z0-9_]*)"/g,
  /code="([a-z][a-z0-9_]*)"/g,
  /\{"error": "([a-z][a-z0-9_]*)"/g,
  // The status dictionary of api/app.py: {404: "not_found", 405: "method_not_allowed"}.
  /\b\d{3}: "([a-z][a-z0-9_]*)"/g,
];
// country/ru.py has code = "ru": the country code of the package, not an error code.
const NOT_ERROR_CODES = new Set(["ru"]);

function pySources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return entry.name === "__pycache__" ? [] : pySources(path);
    return entry.name.endsWith(".py") ? [path] : [];
  });
}

test("every server error code has a key", () => {
  const files = pySources(coreRoot);
  expect(files.map((file) => relative(coreRoot, file))).toContain("errors.py");
  const codes = new Set<string>();
  for (const file of files) {
    const text = readFileSync(file, "utf8");
    for (const pattern of CODE_PATTERNS) for (const match of text.matchAll(pattern)) codes.add(match[1] as string);
  }
  expect(codes.size).toBeGreaterThan(50);
  // A code may carry digits after its first letter: the patterns collect it as well.
  expect(codes.has("never_above_stage_1")).toBe(true);
  // A code from the status dictionary has no "code =" or {"error": …} of its own: its pattern collects it.
  expect(codes.has("method_not_allowed")).toBe(true);
  // Each exception must still be collected from the core, otherwise it is stale.
  expect([...NOT_ERROR_CODES].filter((code) => !codes.has(code))).toEqual([]);
  const missing = [...codes].sort().filter((code) => !NOT_ERROR_CODES.has(code) && !(`errors.${code}` in ru));
  expect(missing).toEqual([]);
});

test("unknown code shows generic text with code", () => {
  expect(errorText(new ApiError(418, "teapot_x", null))).toContain("teapot_x");
});
