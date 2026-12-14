// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";

const srcRoot = fileURLToPath(new URL("../..", import.meta.url));
const tokensCss = fileURLToPath(new URL("../../styles/tokens.css", import.meta.url));
const designMd = fileURLToPath(new URL("../../../../DESIGN.md", import.meta.url));

// Dense data text (tables, legends, hints, chart labels) takes the text-dense token of DESIGN.md, 13 px: neither the
// 12 px text-xs nor a pixel size written by hand.
const LOOSE_DENSE = /(?<![\w-])text-(?:xs|\[\d+(?:\.\d+)?px\])(?![\w-])/;

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return entry.name.endsWith(".tsx") ? [path] : [];
  });
}

function themePairs(css: string): Set<string> {
  const block = /@theme\s*\{([\s\S]*?)\}/.exec(css);
  if (!block?.[1]) throw new Error("theme_block_missing");
  const pairs = new Set<string>();
  for (const match of block[1].matchAll(/(--[\w-]+(?:-\*)?)\s*:\s*([^;]+);/g)) {
    const [, name = "", value = ""] = match;
    if (name.startsWith("--font-") || name === "--color-*") continue;
    pairs.add(`${name}=${value.trim()}`);
  }
  return pairs;
}

function overridePairs(md: string): Set<string> {
  const front = /^---\n([\s\S]*?)\n---/.exec(md.replace(/\r\n/g, "\n"));
  const block = front?.[1] ? /^overrides:\n((?:[ \t]+.*\n?)*)/m.exec(front[1]) : null;
  if (!block?.[1]) throw new Error("overrides_block_missing");
  const pairs = new Set<string>();
  for (const match of block[1].matchAll(/token:\s*'([^']+)',\s*value:\s*'([^']+)'/g)) {
    const [, name = "", value = ""] = match;
    pairs.add(`${name}=${value}`);
  }
  return pairs;
}

test("tokens match DESIGN.md overrides both ways", () => {
  const theme = themePairs(readFileSync(tokensCss, "utf8"));
  const overrides = overridePairs(readFileSync(designMd, "utf8"));
  expect(overrides.size).toBeGreaterThan(0);
  expect([...theme].sort()).toEqual([...overrides].sort());
});

test("dense text uses the token", () => {
  for (const sample of ['className="text-xs"', 'className="md:text-xs/5"', "text-[13px]", "text-[12.5px]"]) {
    expect(LOOSE_DENSE.test(sample), sample).toBe(true);
  }
  for (const sample of ['className="text-dense"', 'className="text-sm text-text-secondary"']) {
    expect(LOOSE_DENSE.test(sample), sample).toBe(false);
  }
  // files: web/src/**/*.tsx, except web/src/test/** and *.test.tsx
  const files = sources(srcRoot)
    .map((file) => relative(srcRoot, file).split(sep).join("/"))
    .filter((file) => !file.startsWith("test/") && !file.endsWith(".test.tsx"));
  expect(files).toContain("components/table.tsx");
  const bad = files.flatMap((file) =>
    readFileSync(join(srcRoot, file), "utf8")
      .split("\n")
      .flatMap((line, index) => (LOOSE_DENSE.test(line) ? [`${file}:${index + 1}`] : [])),
  );
  expect(bad).toEqual([]);
});
