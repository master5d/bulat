import { expect, test } from "vitest";

import { ApiError } from "../api/client";
import operations from "../test/fixtures/inquiry-operations.json";
import tonnage from "../test/fixtures/inquiry-tonnage.json";
import { invalidOf, updateBody } from "./save";
import type { InquiryCard } from "./types";

test("a partial edit produces the complete PUT body without changing precision or position order", () => {
  const card = operations as InquiryCard;
  const positions = [...(tonnage as InquiryCard).positions, ...card.positions];
  const other_lines = [{ kind: "logistics" as const, amount: "123.40", note: null }];
  const { revision, number, inquiry_date, client_name, counterparty_id, legal_entity_id, reply_due, note, load_factor } = card.inquiry;
  const body = updateBody({ ...card, positions, other_lines }, { title: "Revised", urgency_factor: "1.0250" });

  expect(body).toEqual({
    revision, number, inquiry_date, client_name, counterparty_id, legal_entity_id, reply_due, note, load_factor,
    urgency_factor: "1.0250", title: "Revised", positions, other_lines,
  });
  expect(body.positions.map(({ method }) => method)).toEqual(["tonnage", "tonnage", "operations"]);
  expect(body.positions[2]).toMatchObject({ lines: [{ program_minutes: expect.any(String) }, { program_minutes: expect.any(String) }] });
  expect(updateBody({ ...card, other_lines }, { positions: [], other_lines: [], note: null })).toMatchObject({
    positions: [], other_lines: [], note: null, urgency_factor: card.inquiry.urgency_factor,
  });
});

test("only a complete inquiry_invalid detail is treated as a field error", () => {
  const detail = { position: 1, line: null, field: "class_name", reason: "invalid" };
  expect(invalidOf(new ApiError(422, "inquiry_invalid", detail))).toEqual(detail);
  expect(invalidOf(new ApiError(422, "inquiry_invalid", { ...detail, position: "1" }))).toBeNull();
  expect(invalidOf(new ApiError(422, "inquiry_invalid", { ...detail, line: 0 }))).toBeNull();
  expect(invalidOf(new ApiError(422, "invalid_request", detail))).toBeNull();
});
