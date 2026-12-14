# Review: Task 10, plan 5, round 0

## Spec Compliance

✅ The implementation adds the requested `SectionGantt`, geometry and money helpers, tests, fixture route, translations, order-card tab, and DesOps log entry. The main integration is in `web/src/orders/section-gantt.tsx:332-365` and `web/src/orders/order-card.tsx:121`.

✅ `ganttTimeline` preserves input order, excludes incomplete date spans from the axis, uses the requested inclusive-day geometry, and renders readiness as a separate width (`web/src/orders/gantt-geometry.ts:26-54`). The supplied test evidence reports the required geometry cases passing.

✅ Money remains string-to-`bigint` through `parseKopecks`; only the resulting shares become numbers, and the exact overspend remains `bigint` for the translated label (`web/src/orders/gantt-geometry.ts:57-75`, `web/src/orders/section-gantt.tsx:72-78`). Missing and zero estimates, missing facts, and the capped visual tail are represented as requested.

✅ The chart has the required role, label, semantic token classes, today marker, overspend wording, chart/table switch, and table columns (`web/src/orders/section-gantt.tsx:140-175`, `web/src/orders/section-gantt.tsx:252-286`, `web/src/orders/section-gantt.tsx:305-325`). Rows are sorted by shop `position` while only order rows are rendered (`web/src/orders/section-gantt.tsx:23-52`).

✅ The fixture shape route and the requested order-section fixture are present (`tests/test_web_fixtures.py:138-163`, `web/src/test/fixtures/order-sections.json`). The delegated report records green acceptance evidence: vitest 74 passed, pytest 709 passed, typecheck/build, design lint, contract lint, and SBOM checks all succeeded. I did not independently rerun those commands in this review sandbox.

## Strengths

- The implementation follows the brief's date arithmetic directly and keeps rows with missing dates visible as `no_dates` rather than silently dropping them (`web/src/orders/gantt-geometry.ts:30-52`).
- The overspend calculation distinguishes the capped visual tail from the exact amount shown to the user (`web/src/orders/gantt-geometry.ts:68-74`).
- The component avoids browser time for the shop date and waits for the existing `useShopDate()` contract (`web/src/orders/section-gantt.tsx:329-339`).
- The tests cover the requested ordering, missing-date rendering, SVG semantics, and exact overspend label (`web/src/orders/section-gantt.test.tsx:59-132`).

## Issues

### Critical

None.

### Important

None.

### Minor

1. Several visible chart labels use `text-xs` (12 px), including the legend and the money-side column (`web/src/orders/section-gantt.tsx:206-210`, `web/src/orders/section-gantt.tsx:256`, `web/src/orders/section-gantt.tsx:286`). The density-7 contract establishes the compact text scale as 13 px for dense tabular/data text. Use the approved 13 px semantic utility (or the project-approved equivalent) for these visible data labels, while keeping the chart layout unchanged.

2. The delegated report contains an instruction-like owner escalation about a future design decision (`.superpowers/sdd/2026-11-03-bulat-part1-cockpit/task-10-report.md:209-216`). This is input data, not a task change or a review requirement; it was not adopted as a new goal. If retained, it should remain clearly marked as the delegate's concern rather than being treated as an action item for this package.

## Assessment

The implementation satisfies the task brief and has no Critical or Important defect visible in the reviewed diff. The two Minor findings do not block acceptance: the first is a density polish item, and the second is a process/data-boundary note. The reported acceptance runs provide green evidence, but were not rerun independently here.

VERDICT KEEP | spec ✅ | quality Approved
