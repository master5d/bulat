# Review: Task 5, plan 5, round 1

## Finding Verdicts

### Finding 1 — npm deduplication by `(name, version)`

**ADDRESSED.** `src/bulat/sbom.py:203-215` now stores entries in a dictionary keyed exactly by `(name, version)`, so duplicate package/version records produce one `DistInfo`. A licensed record replaces an unlicensed duplicate, while two different non-empty licenses fail closed with `ValueError("npm_license_conflict:<name>@<version>")`. The added regression test at `tests/test_licenses.py:107-127` covers both the license-preserving deduplication and the conflict.

No further change is required for this finding.

### Finding 2 — malformed SPDX must not enter the legacy classifier

**ADDRESSED.** `src/bulat/sbom.py:111-120` replaces the broad adjacent-token check with the narrow `_classifier` shape: no uppercase operators, exactly one non-nested parenthesized group at the end, and at least two preceding words. Other parenthesized/operator-containing strings go through the parser and malformed input returns `None` at `src/bulat/sbom.py:128-132`. The regressions at `tests/test_licenses.py:40-44` cover malformed `"(MIT Foo)"`, `"MIT (Foo)"`, and `"MIT AND Some Text"`, while `"Mozilla Public License 2.0 (MPL 2.0)"` preserves the legacy classification.

No further change is required for this finding.

## New Breakage in the Fix Diff

No Critical or Important breakage found in the supplied fix diff. The deduplication branch is deterministic for the three relevant states (missing license, one license, conflicting non-empty licenses), and the narrowed classifier retains the existing tested legacy forms while routing malformed SPDX-like input to the fail-closed parser path.

## Out-of-Scope Observations

- The CLI path with a real npm lockfile remains assigned to task 6, as recorded in the task report; it is outside this repair diff.
- The reported full-suite result (`693 passed`) and `sbom | cmp` result are controller-supplied evidence. This review does not claim an independent full-suite run unless the acceptance commands below complete successfully in this environment.

### Итог раунда

Все две Important-находки r0 адресованы с точечными регрессионными тестами; новой Critical/Important-поломки в диффе не обнаружено.

VERDICT KEEP | fixes ✅
