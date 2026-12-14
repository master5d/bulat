import { Button } from "@desops/ui-kit/components/button";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, test } from "vitest";

import { t } from "../i18n/t";
import { ConfirmDialog } from "./confirm-dialog";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "./dialog";

// The button mounts the confirmation only while it asks, like the status move of order-edit.tsx; onClose takes it away.
function OnDemand() {
  const [asking, setAsking] = useState(false);
  return (
    <>
      <Button type="button" size="sm" onClick={() => setAsking(true)}>
        {t("order_status.to_active")}
      </Button>
      {asking && (
        <ConfirmDialog
          open
          title={t("order_status.activate_title", { number: "0001" })}
          text={t("order_status.activate_text")}
          confirm={t("order_status.activate_confirm")}
          keep={t("order_status.cancel")}
          sending={false}
          error={null}
          onConfirm={() => undefined}
          onClose={() => setAsking(false)}
        />
      )}
    </>
  );
}

// The dialog stays mounted and open is a state, like the dialog of decision-actions.tsx.
function StaysMounted() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button type="button" size="sm" onClick={() => setOpen(true)}>
        {t("decisions.approve")}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("decisions.approve_title")}</DialogTitle>
            <DialogDescription>{t("decisions.approve_hint")}</DialogDescription>
          </DialogHeader>
        </DialogContent>
      </Dialog>
    </>
  );
}

// Radix gives the focus back after the dialog is gone, in a setTimeout: the focus is awaited.
test("dialog returns focus to the opener when mounted on demand", async () => {
  render(<OnDemand />);
  const user = userEvent.setup();
  const opener = screen.getByRole("button", { name: t("order_status.to_active") });

  await user.click(opener);
  const dialog = await screen.findByRole("dialog");
  expect(dialog.contains(document.activeElement)).toBe(true);
  await user.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await waitFor(() => expect(document.activeElement).toBe(opener));

  await user.click(opener);
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: t("order_status.cancel") }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await waitFor(() => expect(document.activeElement).toBe(opener));
});

test("dialog returns focus to the opener when it stays mounted", async () => {
  render(<StaysMounted />);
  const user = userEvent.setup();
  const opener = screen.getByRole("button", { name: t("decisions.approve") });

  await user.click(opener);
  const dialog = await screen.findByRole("dialog");
  expect(dialog.contains(document.activeElement)).toBe(true);
  await user.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await waitFor(() => expect(document.activeElement).toBe(opener));
});

test("close cross is named in Russian", async () => {
  render(
    <Dialog open>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("order_status.activate_title", { number: "0001" })}</DialogTitle>
          <DialogDescription>{t("order_status.activate_text")}</DialogDescription>
        </DialogHeader>
      </DialogContent>
    </Dialog>,
  );
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByRole("button", { name: t("dialog.close") })).toBeTruthy();
  expect(within(dialog).queryByRole("button", { name: "Close" })).toBeNull();
});

