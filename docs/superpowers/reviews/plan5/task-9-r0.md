# Review: Task 9, plan 5, round 0

## Spec Compliance

✅ The implementation covers the requested order list, client-side status and `going_negative` filtering, order card routes, economics table, forecast-method tooltip, feed rendering, pending decision actions, and placeholder tabs. The relevant entry points are `web/src/orders/orders-page.tsx:93-145`, `web/src/orders/order-card.tsx:107-123`, `web/src/orders/economics-block.tsx:78-138`, and `web/src/orders/feed-block.tsx:61-82`.

✅ The list performs one unfiltered `/reports/orders` request and applies filters locally (`web/src/orders/orders-page.tsx:94-101`). Rows link by `id` (`web/src/orders/orders-page.tsx:60-63`), and rows with `economics_error` show the translated error instead of economic sums (`web/src/orders/orders-page.tsx:70-72`).

✅ Economics uses the shop section order, preserves a missing fact as `факта нет`, formats readiness and money through the shared formatters, and marks negative forecast margin with a critical status badge (`web/src/orders/economics-block.tsx:69-74`, `web/src/orders/economics-block.tsx:107-134`).

✅ The feed is rendered in response order without client sorting, and pending decisions receive `DecisionActions` (`web/src/orders/feed-block.tsx:44-56`, `web/src/orders/feed-block.tsx:67-77`).

✅ The required fixture-shape coverage and the requested route/translation/log changes are present in `tests/test_web_fixtures.py:137-192`, `web/src/app/routes.tsx:36-44`, `web/src/i18n/ru.ts:31-112`, and `logs/desops.log:12-13`.

⚠️ The brief's literal `forecast.method.readiness` wording is not used; the test and implementation use the actual core method `extrapolated` (`web/src/orders/economics.test.tsx:68-76`, `web/src/i18n/ru.ts:90-97`). The report documents that the core exposes `extrapolated`, and the controller context accepts this correction, so this is not a blocking compliance defect.

## Strengths

- The client does not invent zero values for missing economics; it distinguishes missing facts and server-reported economics errors in both UI and tests (`web/src/orders/economics-block.tsx:110-127`, `web/src/orders/orders-page.tsx:70-72`).
- The tooltip has the requested focus/hover behavior, `role="tooltip"`, `aria-describedby`, Escape handling, and no entrance transition (`web/src/components/tooltip.tsx:16-39`).
- The new tests cover the key behavioral branches, including preserving server feed order and ensuring every core forecast method has a translation key (`web/src/orders/economics.test.tsx:95-135`).
- Counterparty loading, failure, and not-found states are explicit rather than silently blank (`web/src/orders/order-card.tsx:41-52`).

## Issues

### Critical

None.

### Important

None.

### Minor

1. `web/src/components/tooltip.tsx:36` uses `text-xs` for visible tooltip text. Under the project density-7 contract, visible primary text should use the 14 px text scale; `text-xs` is 12 px. Replace it with the contract's 14 px semantic text utility (or the project-approved tooltip text token), while retaining the existing no-motion behavior.

## Assessment

The implementation satisfies the task brief and the available acceptance evidence reports green vitest, typecheck, build, pytest, design lint, contract lint, and SBOM checks. The only review finding is a non-blocking density detail in the tooltip. No Critical or Important issue was found.

VERDICT KEEP | spec ✅ | quality Approved
