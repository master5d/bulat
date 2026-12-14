import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { rename } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, expect, test } from "vitest";

import { syncKit } from "./sync-desops-kit.mjs";

const roots: string[] = [];

function put(path: string, text = "x"): void {
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, text, "utf8");
}

function makeKit(root: string, without: string[] = []): string {
  const src = join(root, "src");
  const files = [
    "components/button.tsx",
    "components/button.test.tsx",
    "components/__tests__/card.tsx",
    "hooks/index.ts",
    "lib/utils.ts",
    "index.ts",
    "globals.css",
    "tailwind-theme.ts",
    "tailwind.config.ts",
    "package.json",
    "package-lock.json",
    "node_modules/left-pad/index.js",
  ];
  for (const file of files) {
    if (!without.some((entry) => file === entry || file.startsWith(`${entry}/`))) {
      put(join(src, file));
    }
  }
  return src;
}

function scratch(): string {
  const root = mkdtempSync(join(tmpdir(), "bulat-sync-kit-"));
  roots.push(root);
  return root;
}

afterEach(() => {
  for (const root of roots.splice(0)) {
    rmSync(root, { recursive: true, force: true });
  }
});

// Real copying on disk: the default 5 s is too tight under a loaded full run.
const TIMEOUT_MS = 30_000;

test("sync copies kit entries and skips tests", async () => {
  const root = scratch();
  const src = makeKit(root);
  const dest = join(root, "vendor", "desops-ui-kit");
  put(join(dest, "stale.txt"));

  const { copied } = await syncKit(src, dest);

  expect(existsSync(join(dest, "components", "button.tsx"))).toBe(true);
  expect(existsSync(join(dest, "components", "button.test.tsx"))).toBe(false);
  expect(existsSync(join(dest, "components", "__tests__"))).toBe(false);
  expect(existsSync(join(dest, "node_modules"))).toBe(false);
  expect(existsSync(join(dest, "package-lock.json"))).toBe(false);
  expect(existsSync(join(dest, "stale.txt"))).toBe(false);
  expect(copied).toContain("components/button.tsx");
  expect(readdirSync(join(root, "vendor"))).toEqual(["desops-ui-kit"]);
}, TIMEOUT_MS);

test("sync aborts without replacing on missing file", async () => {
  const root = scratch();
  const src = makeKit(root, ["lib"]);
  const dest = join(root, "vendor", "desops-ui-kit");
  put(join(dest, "marker.txt"), "old");

  await expect(syncKit(src, dest)).rejects.toThrow("kit_entry_missing:lib");

  expect(existsSync(join(dest, "marker.txt"))).toBe(true);
  expect(readdirSync(join(root, "vendor"))).toEqual(["desops-ui-kit"]);
}, TIMEOUT_MS);

test("sync restores the copy when the swap fails", async () => {
  const root = scratch();
  const src = makeKit(root);
  const dest = join(root, "vendor", "desops-ui-kit");
  put(join(dest, "marker.txt"), "old");
  // The first rename moves the copy aside, the second (temp dir into place) fails, the rest are real.
  let calls = 0;
  const move = async (from: string, to: string): Promise<void> => {
    calls += 1;
    if (calls === 2) throw new Error("swap_failed");
    await rename(from, to);
  };

  await expect(syncKit(src, dest, move)).rejects.toThrow("swap_failed");

  expect(readFileSync(join(dest, "marker.txt"), "utf8")).toBe("old");
  expect(existsSync(join(dest, "components"))).toBe(false);
  expect(readdirSync(join(root, "vendor"))).toEqual(["desops-ui-kit"]);
}, TIMEOUT_MS);
