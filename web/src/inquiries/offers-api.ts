export type OfferStatus = "draft" | "issued" | "sent" | "accepted" | "declined" | "replaced";

export type PaymentStage = { share: string; days: number };

export type Offer = {
  id: string;
  inquiry_id: string;
  legal_entity_id: string;
  counterparty_id: string | null;
  number: string;
  version: number;
  status: OfferStatus;
  price_net: string | null;
  vat_rate: string | null;
  vat_amount: string | null;
  price_gross: string | null;
  valid_until: string | null;
  lead_time: string | null;
  payment_terms: PaymentStage[];
  note: string | null;
  issued_at: string | null;
  sent_at: string | null;
  accepted_at: string | null;
  declined_at: string | null;
  decline_reason: string | null;
  order_id: string | null;
  revision: number;
  missing: string[];
  // What the offer lacks but still issues with (план 40: ИНН сторон); never blocks the issue button.
  warnings?: string[];
  expired: boolean;
};

export function offersPath(inquiryId: string): string {
  return `/inquiries/${encodeURIComponent(inquiryId)}/offers`;
}

export function offerPath(offerId: string): string {
  return `/offers/${encodeURIComponent(offerId)}`;
}
