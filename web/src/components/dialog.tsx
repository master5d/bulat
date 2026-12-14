import {
  Dialog,
  DialogContent as KitDialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@desops/ui-kit/components/dialog";
import { type ComponentPropsWithoutRef, type ComponentRef, forwardRef, useCallback, useRef } from "react";

import { t } from "../i18n/t";

type ContentProps = ComponentPropsWithoutRef<typeof KitDialogContent>;

// Radix gives the focus back on close only to a DialogTrigger (its triggerRef), and the dialogs of the cockpit have
// none: they are controlled by open, from a button of the page. So after keep, Escape or a click on the overlay the
// focus fell to body (WCAG 2.4.3). This DialogContent remembers the element that has the focus when the dialog opens,
// still outside it, and gives the focus back to it on close if it is still in the document; otherwise the focus is left
// alone, at body as before. A handler of the caller goes first, and one that prevents the default keeps the focus to
// itself. Every other prop and the ref pass to the kit DialogContent. A candidate for the kit (logs/desops.log).
export const DialogContent = forwardRef<ComponentRef<typeof KitDialogContent>, ContentProps>(
  ({ onOpenAutoFocus, onCloseAutoFocus, ...props }, ref) => {
    const opener = useRef<HTMLElement | null>(null);
    // The kit close button is its last child and carries the English word "Close" in an sr-only span; the kit has no
    // prop for it. aria-label takes over the accessible name, so the cross is read in Russian. A candidate for the kit.
    const content = useCallback(
      (node: ComponentRef<typeof KitDialogContent> | null) => {
        const close = node?.lastElementChild;
        if (close instanceof HTMLButtonElement) close.setAttribute("aria-label", t("dialog.close"));
        if (typeof ref === "function") ref(node);
        else if (ref !== null) ref.current = node;
      },
      [ref],
    );
    return (
      <KitDialogContent
        ref={content}
        {...props}
        onOpenAutoFocus={(event) => {
          // Read before the handler of the caller: it may move the focus into the dialog.
          const active = document.activeElement;
          onOpenAutoFocus?.(event);
          opener.current = active instanceof HTMLElement ? active : null;
        }}
        onCloseAutoFocus={(event) => {
          onCloseAutoFocus?.(event);
          const target = opener.current;
          opener.current = null;
          if (event.defaultPrevented) return;
          event.preventDefault();
          if (target?.isConnected) target.focus();
        }}
      />
    );
  },
);

DialogContent.displayName = "DialogContent";

export { Dialog, DialogDescription, DialogHeader, DialogTitle };
