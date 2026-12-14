import { hasKey, t } from "../i18n/t";

// The allocation categories in the order of MoneyCategory on the server: test_web_categories_match_enum reads the
// values from this literal. The labels live in ru.ts under money.category.<value>.
export const MONEY_CATEGORIES = [
  "client_receipt",
  "salary",
  "payroll_tax",
  "materials",
  "purchased",
  "subcontract",
  "logistics",
  "rent",
  "utilities",
  "consumables",
  "other_operating",
  "equipment",
  "loan",
  "owner",
  "transfer",
  "tax",
] as const;

export type MoneyCategory = (typeof MONEY_CATEGORIES)[number];

// The categories an allocation line may name an order for (ORDER_CATEGORIES of the server, services/accounts.py);
// an invoice is named only for client_receipt.
const WITH_ORDER: ReadonlySet<string> = new Set<MoneyCategory>([
  "client_receipt",
  "materials",
  "purchased",
  "subcontract",
  "logistics",
]);

export function allowsOrder(category: string): boolean {
  return WITH_ORDER.has(category);
}

export function allowsInvoice(category: string): boolean {
  return category === "client_receipt";
}

// A category the cockpit does not know yet shows its code instead of an empty cell.
export function categoryLabel(category: string): string {
  const key = `money.category.${category}`;
  return hasKey(key) ? t(key) : category;
}
