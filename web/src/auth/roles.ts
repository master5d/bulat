import type { Role } from "./auth-context";

export const OFFICE: Role[] = ["owner", "staff", "technologist"];

export function isOffice(role: Role | null | undefined): boolean {
  return role != null && OFFICE.includes(role);
}

export function isReviewer(role: Role | null | undefined): boolean {
  return role === "owner" || role === "technologist";
}
