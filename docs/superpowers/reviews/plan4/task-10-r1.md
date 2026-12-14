## Finding Verdicts

### Important

- **ADDRESSED** — `src/bulat/demo/statement.py:100-105` now checks `ShopSettings` for the seeded name `Демо-цех` and requires the ООО account number to start with `00`; `_rule_tax_ids` at `src/bulat/demo/statement.py:74-92` requires the tax identifiers used by statement rules to carry the same fictional prefix. Each failed check raises `DemoRefused` before statement generation and before `import_and_allocate`. The regression test `tests/test_demo_statement.py:64-73` exercises the three broken-marker cases with colliding seeded names and asserts that no statement operations were created. This matches the controller's stated fail-closed invariant; the unsafe path from r0 is closed.

## New Breakage in the Fix Diff

### Critical

- None found.

### Important

- None found in the implementation or regression test. The guard is fail-closed and precedes all database mutation performed by the statement import.

### Minor

- None found.

## Out-of-Scope Observations

- `README.md` is included in the supplied fix diff (`README.md:18-21`) even though this package declares README outside the files to touch. The text documents the new behavior and does not introduce a behavioral defect, but the controller should decide separately whether to retain or omit that documentation edit.
- The reported full-suite result is process evidence from the supplied fix report. The package pytest acceptance command was attempted, but `uv` exited before test collection with `Failed to initialize cache ... <uv-cache> ... Access is denied`; no independent PostgreSQL test run was obtained.

## Итог раунда

The sole r0 Important finding is addressed by independent demo-state checks and a real regression test. No Critical or Important breakage was found in the fix implementation. The README scope observation does not alter the functional verdict.

VERDICT KEEP | fixes ✅
