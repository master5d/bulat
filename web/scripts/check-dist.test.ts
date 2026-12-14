// @vitest-environment node
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test } from "vitest";

import { checkDist, REQUIRED_CLASSES } from "./check-dist.mjs";
import { precacheList, renderSw } from "./pwa-plugin.mjs";

// The motion floor of web/src/styles/motion.css as the minifier emits it.
const floor =
  "*,:before,:after{animation:none;transition-property:color,background-color,border-color,outline-color,text-decoration-color,fill,stroke}";
const fullCss = floor + REQUIRED_CLASSES.map((cls) => `${cls}{color:red}`).join("");

test("flags external script", () => {
  const found = checkDist([
    { path: "index.html", text: '<script type="module" src="https://x/y.js"></script>' },
  ]);
  expect(found[0]).toBe("external_ref:index.html:https://x/y.js");
  expect(found).toContain("missing_class:.bg-primary");
});

test("flags url(http) in css", () => {
  const external = checkDist([
    { path: "assets/index.css", text: `a{background:url(http://x/a.png)}${fullCss}` },
  ]);
  expect(external).toEqual(["external_ref:assets/index.css:http://x/a.png"]);

  const inline = checkDist([
    { path: "assets/index.css", text: `a{background:url(data:image/png;base64,AAAA)}${fullCss}` },
  ]);
  expect(inline).toEqual([]);
});

test("flags missing material class", () => {
  const css = REQUIRED_CLASSES.filter((cls) => cls !== ".bg-primary")
    .map((cls) => `${cls}{color:red}`)
    .join("");
  expect(checkDist([{ path: "assets/index.css", text: `.bg-primary-container{color:red}${floor}${css}` }])).toEqual([
    "missing_class:.bg-primary",
  ]);
});

test("flags keyframes in css", () => {
  const found = checkDist([
    { path: "assets/index.css", text: `@keyframes spin{to{transform:rotate(360deg)}}${fullCss}` },
    { path: "assets/extra.css", text: "@keyframes enter { from { opacity: 0 } }" },
  ]);
  expect(found).toEqual(["keyframes:assets/index.css:spin", "keyframes:assets/extra.css:enter"]);
});

test("flags missing motion floor", () => {
  const classes = REQUIRED_CLASSES.map((cls) => `${cls}{color:red}`).join("");
  const check = (css: string) => checkDist([{ path: "assets/index.css", text: css + classes }]);

  expect(check("")).toEqual(["missing_motion_floor"]);
  // The transition-colors list starts with the same seven properties and continues; it is not the floor.
  expect(
    check(
      "*{animation:none;transition-property:color,background-color,border-color,outline-color,text-decoration-color,fill,stroke,--tw-gradient-from,--tw-gradient-via,--tw-gradient-to}",
    ),
  ).toEqual(["missing_motion_floor"]);
  // Without animation:none, on a non-universal selector, or inside a layer it does not outrank the utilities.
  expect(check(floor.replace("animation:none;", ""))).toEqual(["missing_motion_floor"]);
  expect(check(floor.replace("*,:before,:after", ".x"))).toEqual(["missing_motion_floor"]);
  expect(check(`@layer base{${floor}}`)).toEqual(["missing_motion_floor"]);

  expect(check(floor)).toEqual([]);
  expect(
    check(
      "/*! tailwindcss */\n*, *::before, *::after {\n  animation: none;\n  transition-property: color, background-color, border-color, outline-color, text-decoration-color, fill, stroke;\n}",
    ),
  ).toEqual([]);
});

test("check-dist flags missing precache", () => {
  const found = checkDist([{ path: "assets/index.css", text: fullCss }], {
    assets: ["assets/x.js"],
    sw: 'const PRECACHE = ["/assets/y.js"];',
    manifest: true,
  });
  expect(found).toContain("precache_missing:assets/x.js");

  // False pass prevention
  const falsePass = checkDist([{ path: "assets/index.css", text: fullCss }], {
    assets: ["assets/x.js"],
    sw: '// "/assets/x.js"\nconst PRECACHE = ["/assets/x.jsx"];',
    manifest: true,
  });
  expect(falsePass).toContain("precache_missing:assets/x.js");
  expect(falsePass).toContain("precache_extra:/assets/x.jsx");

  // Exact match with real format
  const template = readFileSync(resolve(import.meta.dirname, "../pwa/sw-template.js"), "utf8");
  const core = readFileSync(resolve(import.meta.dirname, "../pwa/sw-core.js"), "utf8");
  const swExact = renderSw(template, core, precacheList(["assets/b.css", "assets/a.js", "index.html"]));
  const matchFound = checkDist([{ path: "assets/index.css", text: fullCss }], {
    assets: ["assets/a.js", "assets/b.css"],
    sw: swExact,
    manifest: true,
  });
  expect(matchFound.filter((f) => f.startsWith("precache_"))).toEqual([]);

  // Unreadable formats
  const unreadable1 = checkDist([{ path: "assets/index.css", text: fullCss }], {
    assets: ["assets/x.js"],
    sw: 'self.addEventListener("install", () => {});',
    manifest: true,
  });
  expect(unreadable1.filter((f) => f.startsWith("precache_"))).toEqual(["precache_unreadable:sw.js"]);

  const unreadable2 = checkDist([{ path: "assets/index.css", text: fullCss }], {
    assets: ["assets/x.js"],
    sw: "const PRECACHE = [1, 2];",
    manifest: true,
  });
  expect(unreadable2.filter((f) => f.startsWith("precache_"))).toEqual(["precache_unreadable:sw.js"]);
});

test("check-dist requires sw and manifest", () => {
  const found = checkDist([{ path: "assets/index.css", text: fullCss }], {
    assets: [],
    sw: null,
    manifest: false,
  });
  expect(found).toContain("missing_file:sw.js");
  expect(found).toContain("missing_file:manifest.webmanifest");
});

