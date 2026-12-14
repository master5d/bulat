# Review: Task 6, plan 5, round 0

## Spec Compliance

- ❌ Issues found: the bootstrap document contains a visible user-facing string outside `t()` at `web/index.html:6`; the global constraint requires visible strings to come from `web/src/i18n/ru.ts`. Move title setup to the i18n-backed application bootstrap (or otherwise make the title follow the task 7 i18n contract).
- ❌ Issues found: the vendored ui-kit contains motion forbidden by the approved dials at `web/vendor/desops-ui-kit/components/dialog.tsx:19,36` (`animate-*`) and `web/vendor/desops-ui-kit/components/morphing-card.tsx:6` (`transition-all`). The package README also lists Dialog as used at `web/vendor/README.md:33-40`. Update the source ui-kit to a no-motion variant and re-run `sync-kit`; do not hand-edit the vendor copy.
- ⚠️ Cannot verify from the diff alone: the report says `lint-design` scanned only git-tracked files while these new files are untracked in the current worktree (`task-6-report.md`, “Сомнения и находки”). Re-run that lint after the controller stages the named files so the new web files are actually covered.

## Strengths

- The requested package surface is present: exact versions and Node engine are declared in `web/package.json:6-35`, with the required Vite, Tailwind, test, and sync scripts.
- The synchronization boundary is clear and tested: `web/scripts/sync-desops-kit.mjs:9-73` validates every required entry, filters test/lock/node_modules content, and preserves the previous destination on a missing entry; the two corresponding tests exercise both success and abort paths.
- The supply-chain gates are concrete: `tests/test_web_package.py:11-36` checks Linux bindings, exact versions, and the Node engine; `tests/test_licenses.py:86-100` checks npm licenses, ownership, and the generated two-table SBOM.
- The controller report records green external acceptance results: 8 Vitest tests, typecheck, build, 697 pytest tests, SBOM comparison, and both DesOps checks. I did not re-run those commands in this sandbox, as the package explicitly says not to run the unavailable npm/pytest environment here.

## Issues

### Critical (Must Fix)

None.

### Important (Should Fix)

- `web/index.html:6` — `Булат` is a visible string bypassing the required i18n path. This creates a contract violation before any task 7 screen is mounted. Remove the literal from the HTML and set the title through the i18n-backed bootstrap, or add the agreed bootstrap translation mechanism before merging.
- `web/vendor/desops-ui-kit/components/dialog.tsx:19,36` and `web/vendor/desops-ui-kit/components/morphing-card.tsx:6` — the delivered web tree contains forbidden appearance/movement animation classes under motion dial 2/2/7. Dialog is documented as an intended component at `web/vendor/README.md:33-40`, so this is not merely an unused dependency concern. Fix the upstream ui-kit source (preserving the no-hand-edit rule), then regenerate the vendor copy and add a gate that rejects `animate-*`/`transition-all` in the permitted web surface.

### Minor (Nice to Have)

- `web/index.html:6` — the title could be covered by a regression test once the i18n bootstrap exists, preventing a future literal from being reintroduced.

## Assessment

**Task quality:** Needs fixes

**Reasoning:** The package has a solid, well-tested scaffold and the controller reports the requested acceptance suite green, but two binding cabin-contract violations remain in the delivered tree. The first is directly in the bootstrap; the second requires correcting the ui-kit source and resynchronizing rather than editing the vendor copy.

VERDICT DROP | исправить i18n-строку title и запрещённые motion-классы в ui-kit, затем пересинхронизировать копию
