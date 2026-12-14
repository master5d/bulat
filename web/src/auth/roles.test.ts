import { expect, test } from "vitest";

import type { Role } from "./require-role";
import { isOffice, isReviewer, OFFICE } from "./roles";

test("office includes owner, staff and technologist", () => {
  const roles: Role[] = ["owner", "staff", "technologist"];
  expect(OFFICE).toEqual(roles);
  for (const role of roles) expect(isOffice(role)).toBe(true);
  for (const role of ["master", null, undefined] as const) expect(isOffice(role)).toBe(false);
});

test("owner and technologist can review inquiries", () => {
  expect(isReviewer("owner")).toBe(true);
  expect(isReviewer("technologist")).toBe(true);
  for (const role of ["staff", "master", null, undefined] as const) expect(isReviewer(role)).toBe(false);
});
