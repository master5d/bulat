import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, test } from "vitest";

import { AuthProvider } from "./auth-context";
import { LoginPage } from "./login-page";

test("login page shows the product slogan above the form", () => {
  render(
    <MemoryRouter initialEntries={["/login"]}>
      <AuthProvider>
        <LoginPage />
      </AuthProvider>
    </MemoryRouter>,
  );
  expect(screen.getByText("Оставь кующего у наковальни")).toBeTruthy();
});
