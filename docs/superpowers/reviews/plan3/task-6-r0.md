### Spec Compliance

- ✅ Spec compliant. `RunOutcome` is a frozen dataclass and `run_rules` accepts an initiator, creates a UUID, runs allocation inside the required journal frame, and records one `AllocationRun` journaled as `allocation.run` (`src/bulat/services/allocation.py:47-51`, `src/bulat/services/allocation.py:163-171`).
- ✅ Spec compliant. Imports pass their actor into the allocation run, rule allocations retain the run document, and the API returns the run identifier and initiator (`src/bulat/services/allocation.py:218-221`, `src/bulat/api/routers/money.py:168-171`).
- ✅ Spec compliant. Rule movement handles missing and inactive rules, no-op movement, swaps through `max(position) + 1`, and journals each mutation under `allocation_rule.move` (`src/bulat/services/allocation.py:112-137`).
- ✅ Spec compliant. The API schema enforces `position >= 1`, the route is registered with the required human action, and the registry route expectation is updated (`src/bulat/api/schemas.py:203-204`, `src/bulat/api/routers/money.py:163-165`, `tests/test_registry.py:20`).
- ✅ Spec compliant. Both rule creation and movement catch only the named PostgreSQL index violation as `RulePositionTaken`, while other integrity errors are re-raised (`src/bulat/services/allocation.py:67-70`, `src/bulat/services/allocation.py:92-100`, `src/bulat/services/allocation.py:133-136`).

### Strengths

- The implementation keeps the existing allocation algorithm in `_allocate_by_rules`, limiting the new orchestration responsibilities to run identity, framing, and persistence (`src/bulat/services/allocation.py:163-198`).
- The nested transaction scopes protect the session after a position race and preserve the required journal entries for a successful three-step swap (`src/bulat/services/allocation.py:92-100`, `src/bulat/services/allocation.py:119-136`).
- Tests exercise real service and API behavior for run persistence, journal source documents, importer identity, swaps, inactive/no-op/not-found cases, index races, released positions, and request validation (`tests/test_allocation.py:338-388`, `tests/test_api_money.py:194-204`).
- The explicit `started_at` makes the run timestamp part of the journaled inserted state, while the report stores the five report counters as required (`src/bulat/services/allocation.py:163-170`).

### Issues

#### Critical (Must Fix)

None.

#### Important (Should Fix)

None.

#### Minor (Nice to Have)

None.

### Assessment

**Task quality:** Approved

**Reasoning:** The diff implements every specified interface and edge case with focused transaction and journal handling. The added tests verify the externally relevant behavior and the reported full-suite result is consistent with the requested acceptance criteria.

VERDICT KEEP | spec ✅ | quality Approved
