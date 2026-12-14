### Spec Compliance

- ❌ Issues found: the `demo statement` path does not establish that the database contains the demo shop. `load_statement` looks up only a bank account by the generic name and active allocation rules (`src/bulat/demo/statement.py:240-243`); it never checks `ShopSettings` or another demo-specific marker. Consequently, a non-demo shop can receive the synthetic statement if it happens to have an account named `Расчётный счёт ООО` and matching rule names, contrary to the brief's “нет демо-цеха → DemoRefused” requirement. Fix by checking the seeded demo-shop identity/state (and refusing before import), or by using a dedicated invariant that cannot be satisfied by an arbitrary production shop.
- ⚠️ Cannot verify from diff alone: the reported PostgreSQL-backed full-suite result and the claimed red/green sequence are process evidence supplied in `task-10-report.md:18-30`; the controller should retain the recorded `590 passed` run and independently execute the two package acceptance commands.

### Strengths

- The implementation adds the requested module, CLI subcommand, README entry, and tests without changing the protected source/test boundaries outside the task files (`.superpowers/sdd/2026-11-02-bulat-part1-dispatcher/task-10-review-r0.diff:2-15`).
- The statement has the requested 24 deterministic operations, stable external IDs, month-to-date period, fictional `00`-prefixed requisites, and a single injection-purpose line (`src/bulat/demo/statement.py:181-210`, `src/bulat/demo/statement.py:245-265`).
- Import is delegated to the existing idempotent import-and-rule pipeline, so the repeat path reports zero newly created operations and the tests exercise the real database/API path (`src/bulat/demo/statement.py:263-265`, `tests/test_demo_statement.py:341-346`).
- The CLI preserves the no-database refusal and handles `DemoRefused` as exit code 2 with `demo_refused` on stderr (`src/bulat/cli.py:68-73`, `src/bulat/cli.py:108-124`).

### Issues

#### Critical (Must Fix)

#### Important (Should Fix)

- `src/bulat/demo/statement.py:240-243` — missing demo-shop identity/state validation allows `demo statement` to mutate a non-demo shop's database when account and rule names are present. This violates an explicit refusal contract and makes the command unsafe outside the seeded demo fixture. Add a fail-closed demo-shop check before `_rule_tax_ids`/`import_and_allocate`, and add a regression test with a non-demo shop that has colliding account/rule names.

#### Minor (Nice to Have)

### Assessment

**Task quality:** Needs fixes

**Reasoning:** The core statement generation, idempotent import, rule allocation, CLI wiring, and end-to-end test coverage are coherent. The missing demo-shop guard is a direct behavioral miss at the command's safety boundary, so the implementation should not be approved until it is fail-closed.

VERDICT DROP | добавить fail-closed проверку именно демо-цеха перед загрузкой выписки и регрессионный тест
