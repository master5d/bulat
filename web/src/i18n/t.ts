import { type MessageKey, ru } from "./ru";

export type Params = Record<string, string | number>;

export function hasKey(key: string): key is MessageKey {
  return Object.prototype.hasOwnProperty.call(ru, key);
}

// A missing parameter stays as {name} in the text, so it is visible on screen and in tests.
function fill(text: string, params?: Params): string {
  if (params === undefined) return text;
  return text.replace(/\{(\w+)\}/g, (whole, name: string) =>
    Object.prototype.hasOwnProperty.call(params, name) ? String(params[name]) : whole,
  );
}

export function t(key: MessageKey, params?: Params): string {
  return fill(ru[key], params);
}

const plurals = new Intl.PluralRules("ru");

// An unknown plural key shows the key itself, never an empty string.
export function tp(base: string, count: number, params?: Params): string {
  const key = `${base}_${plurals.select(count)}`;
  const merged = { ...params, count };
  return hasKey(key) ? t(key, merged) : fill(key, merged);
}
