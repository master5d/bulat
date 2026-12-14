// A stub of the GET /setup answer, built by the contract of the server (plan 48, task 1): seven steps in the fixed order.
export const STEP_KEYS = ["shop", "requisites", "sections", "workers", "pricing", "coefficients", "access"] as const;
export type StepKey = (typeof STEP_KEYS)[number];

export type SetupStep = { key: StepKey; done: boolean; count: number | null; missing: string[] };
export type SetupReply = { steps: SetupStep[]; done: number; total: number; complete: boolean };

type StepOverride = { count?: number | null; missing?: string[] };

// `doneKeys` are the finished steps; `overrides` set a count or the missing codes of a step.
export function setupReply(doneKeys: readonly StepKey[], overrides: Partial<Record<StepKey, StepOverride>> = {}): SetupReply {
  const steps = STEP_KEYS.map((key): SetupStep => {
    const done = doneKeys.includes(key);
    const extra = overrides[key] ?? {};
    const countable = key === "sections" || key === "workers";
    const defaultMissing = key === "pricing" ? ["tariffs_empty", "operations_empty", "material_rules_empty"] : [`${key}_empty`];
    return {
      key,
      done,
      count: extra.count ?? (countable && done ? 2 : null),
      missing: done ? [] : (extra.missing ?? defaultMissing),
    };
  });
  const count = doneKeys.length;
  return { steps, done: count, total: STEP_KEYS.length, complete: count === STEP_KEYS.length };
}
