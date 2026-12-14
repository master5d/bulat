import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";

import { DemoModeProvider } from "./app/demo-mode";
import { AppRoutes } from "./app/routes";
import { AuthProvider } from "./auth/auth-context";
import { t } from "./i18n/t";
import "./styles/tokens.css";
import "./styles/print.css";

const container = document.getElementById("root");
if (!container) throw new Error("root_missing");

// The tab title comes from ru.ts like every other visible string.
document.title = t("app.title");

createRoot(container).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <DemoModeProvider>
          <AppRoutes />
        </DemoModeProvider>
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
);
