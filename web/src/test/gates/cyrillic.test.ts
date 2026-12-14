// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";

import { t } from "../../i18n/t";

const srcRoot = fileURLToPath(new URL("../..", import.meta.url));
const webRoot = fileURLToPath(new URL("../../..", import.meta.url));
const CYRILLIC = /[Ѐ-ӿ]/;

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return /\.(ts|tsx)$/.test(entry.name) ? [path] : [];
  });
}

// Blank out /* ... */ and // ... comments outside string literals; newlines stay so line numbers hold.
function stripComments(text: string): string {
  let out = "";
  let quote: string | null = null;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i] as string;
    const next = text[i + 1];
    if (quote !== null) {
      out += ch;
      if (ch === "\\") {
        out += next ?? "";
        i += 1;
      } else if (ch === quote) {
        quote = null;
      }
      continue;
    }
    if (ch === "/" && next === "/") {
      while (i < text.length && text[i] !== "\n") i += 1;
      out += "\n";
      continue;
    }
    if (ch === "/" && next === "*") {
      i += 2;
      while (i < text.length && !(text[i] === "*" && text[i + 1] === "/")) {
        if (text[i] === "\n") out += "\n";
        i += 1;
      }
      i += 1;
      continue;
    }
    if (ch === '"' || ch === "'" || ch === "`") quote = ch;
    out += ch;
  }
  return out;
}

function violations(name: string, text: string): string[] {
  return text.split("\n").flatMap((line, index) => (CYRILLIC.test(line) ? [`${name}:${index + 1}`] : []));
}

test("no cyrillic outside i18n", () => {
  // files: web/src/**/*.{ts,tsx}, except web/src/i18n/**, web/src/test/** and *.test.{ts,tsx}; plus web/index.html
  const files = sources(srcRoot)
    .map((file) => relative(srcRoot, file).split(sep).join("/"))
    .filter((file) => !file.startsWith("i18n/") && !file.startsWith("test/") && !/\.test\.tsx?$/.test(file));
  expect(files).toContain("main.tsx");
  const bad = files.flatMap((file) => violations(file, stripComments(readFileSync(join(srcRoot, file), "utf8"))));
  bad.push(...violations("index.html", readFileSync(join(webRoot, "index.html"), "utf8")));
  expect(bad).toEqual([]);
});

test("document title comes from i18n", () => {
  expect(t("app.title")).toBe("Булат");
  const main = readFileSync(join(srcRoot, "main.tsx"), "utf8");
  expect(main).toMatch(/document\.title\s*=\s*t\(\s*["']app\.title["']\s*\)/);
  const html = readFileSync(join(webRoot, "index.html"), "utf8");
  expect(html).not.toMatch(/<title[\s>]/i);
});
