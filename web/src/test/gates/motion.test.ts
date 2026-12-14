// @vitest-environment node
// Motion 2 from DESIGN.md: no appearance, expand or movement animation; only color changes of ui-kit primitives
// and the focus ring. Bulat code adds no transitions of its own: a color transition belongs only to ui-kit
// primitives, and the motion floor (styles/motion.css) keeps it for them.
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";

const srcRoot = fileURLToPath(new URL("../..", import.meta.url));

// The floor itself (styles/motion.css) is the one place allowed to name transition properties.
const MOTION_FLOOR = "styles/motion.css";

const MOTION_RULES: { name: string; pattern: RegExp }[] = [
  // Tailwind animation utilities with any variant prefix; animate-none is allowed.
  { name: "animate", pattern: /(?<![\w-])animate-(?!none(?![\w-]))[\w[\]=.-]*/ },
  // Any Tailwind transition and transition-* utility (transition-colors too), CSS and React transition properties:
  // Bulat code adds no transitions; a color transition is only for ui-kit primitives, the floor keeps it.
  { name: "transition", pattern: /(?<![\w-])transition(?!\w)[\w[\]=.-]*/ },
  { name: "keyframes", pattern: /@keyframes\b/ },
  { name: "animation", pattern: /(?<![\w-])animation(?!\w)[\w-]*/ },
];

function motionViolations(text: string): string[] {
  return MOTION_RULES.flatMap(({ name, pattern }) => {
    const match = pattern.exec(text);
    return match ? [`${name}:${match[0]}`] : [];
  });
}

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return /\.(ts|tsx|css)$/.test(entry.name) ? [path] : [];
  });
}

test("motion rules catch forbidden and allow motion-free classes", () => {
  const forbidden = [
    'className="data-[state=open]:animate-in"',
    'className="animate-spin"',
    'className="transition"',
    'className="transition-all"',
    'className="transition-transform"',
    'className="transition-opacity"',
    'className="transition-shadow"',
    'className="transition-colors"',
    "@keyframes x {}",
    "a { transition: opacity 1s }",
    "a { animation-name: x }",
    'style={{ transition: "opacity 1s" }}',
  ];
  for (const sample of forbidden) expect(motionViolations(sample), sample).not.toEqual([]);

  const allowed = [
    'className="animate-none"',
    'className="duration-150"',
    'import { useTransition } from "react";',
  ];
  for (const sample of allowed) expect(motionViolations(sample), sample).toEqual([]);
});

test("no motion outside the floor in web/src", () => {
  const files = sources(srcRoot)
    .map((file) => relative(srcRoot, file).split(sep).join("/"))
    .filter((file) => !file.startsWith("test/") && !/\.test\.tsx?$/.test(file) && file !== MOTION_FLOOR);
  expect(files).toContain("styles/tokens.css");
  const bad = files.flatMap((file) =>
    motionViolations(readFileSync(join(srcRoot, file), "utf8")).map((hit) => `${file}: ${hit}`),
  );
  expect(bad).toEqual([]);
});
