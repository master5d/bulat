// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";

const srcRoot = fileURLToPath(new URL("../..", import.meta.url));
const COLOR = /#[0-9a-fA-F]{3,8}\b|rgba?\(/;

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return /\.(ts|tsx|css)$/.test(entry.name) ? [path] : [];
  });
}

test("hex and rgb only in tokens.css", () => {
  const files = sources(srcRoot).map((file) => relative(srcRoot, file).split(sep).join("/"));
  expect(files).toContain("styles/tokens.css");
  const bad = files.filter(
    (file) => file !== "styles/tokens.css" && COLOR.test(readFileSync(join(srcRoot, file), "utf8")),
  );
  expect(bad).toEqual([]);
});
