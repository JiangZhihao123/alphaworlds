import type { Mode, WorldType } from "./types";

export const worldTitle: Record<WorldType, string> = { controlled: "Controlled", realistic: "Realistic" };
export const modeTitle: Record<Mode, string> = { training: "Training", blind: "Blind evaluation" };

const dateFormat = new Intl.DateTimeFormat("en", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "UTC",
});
export const numberFormat = new Intl.NumberFormat("en", { maximumFractionDigits: 4 });

export function label(value: string) {
  const words = value.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function shortId(id: string) {
  return id.slice(0, 8);
}

export function date(value: string) {
  const timestamp = new Date(value);
  return Number.isNaN(timestamp.valueOf()) ? "Time unavailable" : `${dateFormat.format(timestamp)} UTC`;
}

export function authorName(author: { username: string; display_name: string | null } | null) {
  return author?.display_name || author?.username || "Unavailable author";
}
