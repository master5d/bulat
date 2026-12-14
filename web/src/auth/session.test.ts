import { expect, test } from "vitest";

import { setToken } from "./session";

test("token lives in sessionStorage only", () => {
  sessionStorage.clear();
  localStorage.clear();
  setToken("x");
  expect(sessionStorage.getItem("bulat.session")).toBe("x");
  expect(localStorage.length).toBe(0);
  expect(document.cookie).toBe("");
});
