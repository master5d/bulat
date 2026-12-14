import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

import { resetShopTimezone } from "../inquiries/shop-timezone";

afterEach(() => {
  cleanup();
  resetShopTimezone();
});
