// The human token lives only in sessionStorage: it dies with the tab, never in localStorage or cookies.
export const TOKEN_KEY = "bulat.session";

export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  sessionStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  sessionStorage.removeItem(TOKEN_KEY);
}
