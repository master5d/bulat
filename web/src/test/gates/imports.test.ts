// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";

const srcRoot = fileURLToPath(new URL("../..", import.meta.url));

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return /\.(ts|tsx)$/.test(entry.name) ? [path] : [];
  });
}

// The package root pulls in MUI and emotion; the cockpit does not use these four components (D2).
const FORBIDDEN = [
  /from\s+["']@desops\/ui-kit["']/,
  /from\s+["']@desops\/ui-kit\/components\/(data-table|material-theme-provider|theme-provider|theme-toggle)["']/,
];

// The kit Input frames itself with border-surface, the panel color of the light theme: the cockpit takes it only
// through its wrapper, which gives the frame the outline token of DESIGN.md.
const KIT_INPUT = /from\s+["']@desops\/ui-kit\/components\/input["']/;

// The kit DialogContent gives the focus back on close only to a DialogTrigger, and the dialogs of the cockpit open by
// their open prop: the cockpit takes the kit dialog only through its wrapper, which gives the focus back to the element
// that opened the dialog.
const KIT_DIALOG = /from\s+["']@desops\/ui-kit\/components\/dialog["']/;

test("imports are per component", () => {
  const files = sources(srcRoot);
  expect(files.length).toBeGreaterThan(0);
  const bad = files.flatMap((file) => {
    const text = readFileSync(file, "utf8");
    return FORBIDDEN.some((pattern) => pattern.test(text)) ? [relative(srcRoot, file)] : [];
  });
  expect(bad).toEqual([]);
});

test("kit input only through TextInput", () => {
  const files = sources(srcRoot).map((file) => relative(srcRoot, file).split(sep).join("/"));
  expect(files).toContain("components/block.tsx");
  const importers = files.filter((file) => KIT_INPUT.test(readFileSync(join(srcRoot, file), "utf8")));
  expect(importers).toEqual(["components/text-input.tsx"]);
});

test("kit dialog only through components/dialog", () => {
  const files = sources(srcRoot).map((file) => relative(srcRoot, file).split(sep).join("/"));
  expect(files).toContain("components/block.tsx");
  const importers = files.filter((file) => KIT_DIALOG.test(readFileSync(join(srcRoot, file), "utf8")));
  expect(importers).toEqual(["components/dialog.tsx"]);
});
