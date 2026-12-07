import { headers } from "next/headers";
import { cache } from "react";
import type { Search, Session } from "./types";

export type Result<T> = { ok: true; data: T } | { ok: false; status: number };

export async function readApi<T>(path: string, withSession = false): Promise<Result<T>> {
  const cookie = withSession ? (await headers()).get("cookie") : null;
  const apiOrigin = process.env.INTERNAL_API_URL;
  if (!apiOrigin) return { ok: false, status: 503 };

  try {
    const response = await fetch(new URL(`/internal${path}`, apiOrigin), {
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(5000),
      headers: cookie ? { Cookie: cookie, Accept: "application/json" } : { Accept: "application/json" },
    });
    if (!response.ok) return { ok: false, status: response.status };
    return { ok: true, data: await response.json() as T };
  } catch {
    return { ok: false, status: 503 };
  }
}

export const getSession = cache(() => readApi<Session>("/me", true));

export function param(search: Search, key: string) {
  const value = search[key];
  return typeof value === "string" ? value : "";
}

export function query(path: string, filters: Record<string, string | null | undefined>) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value) params.set(key, value);
  }
  return params.size ? `${path}?${params}` : path;
}

export function isUuid(value: string) {
  return /^[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}$/i.test(value);
}
