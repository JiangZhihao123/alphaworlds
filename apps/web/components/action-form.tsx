"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import type { Session } from "@/lib/types";

type Field = { name: string; type?: "boolean" | "number" };
type Method = "POST" | "PATCH" | "PUT" | "DELETE";
type Action = {
  path: string;
  method?: Method;
  fields?: Field[];
  payload?: Record<string, string | boolean>;
};
type Props = Action & {
  children?: ReactNode;
  label: string;
  success?: string;
  redirectTo?: string;
  resourcePath?: string;
  confirm?: string;
  reset?: boolean;
  primary?: boolean;
  compact?: boolean;
};

class ActionError extends Error {}

function useFormReady() {
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);
  return ready;
}

async function mutate({ path, method = "POST", fields = [], payload = {} }: Action, values: FormData) {
  const sessionResponse = await fetch("/internal/me", { cache: "no-store" });
  if (!sessionResponse.ok && sessionResponse.status !== 401) {
    throw new ActionError("The site could not verify your session. Try again.");
  }
  const session = sessionResponse.ok ? await sessionResponse.json() as Session : null;
  if (!session?.user || !session.csrf_token) {
    throw new ActionError("Your session has ended. Sign in again to continue.");
  }

  const body: Record<string, string | boolean | number> = { ...payload };
  for (const { name, type } of fields) {
    const value = values.get(name);
    if (type === "boolean") body[name] = value === "on";
    else if (type === "number") body[name] = Number(value);
    else if (typeof value === "string") body[name] = value;
  }

  const response = await fetch(`/internal${path}`, {
    method,
    cache: "no-store",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": session.csrf_token },
    body: method === "DELETE" ? undefined : JSON.stringify(body),
  });
  if (response.ok) return response;
  switch (response.status) {
    case 400:
    case 422:
      throw new ActionError("The service rejected these values. Review the fields and try again.");
    case 401:
      throw new ActionError("Your session has ended. Sign in again to continue.");
    case 403:
      throw new ActionError("This action was denied. Refresh the page to check your session and permissions.");
    case 404:
      throw new ActionError("This item is no longer available. Refresh the page.");
    case 409:
      throw new ActionError("This item changed or the action has already been recorded. Refresh the page.");
    case 429:
      throw new ActionError("Too many requests. Wait a moment and try again.");
    default:
      throw new ActionError("The service could not complete the action. Try again.");
  }
}

export function ActionForm({ children, label, success, redirectTo, resourcePath, confirm, reset, primary, compact, ...action }: Props) {
  const router = useRouter();
  const ready = useFormReady();
  const inFlight = useRef(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current || (confirm && !window.confirm(confirm))) return;
    inFlight.current = true;
    const form = event.currentTarget;
    const values = new FormData(form);
    setPending(true);
    setError("");
    setMessage("");
    try {
      const response = await mutate(action, values);
      if (reset) form.reset();
      setMessage(success ?? "Saved.");
      if (resourcePath) {
        const { id } = await response.json() as { id: string };
        window.location.assign(`${resourcePath}/${encodeURIComponent(id)}`);
      } else if (redirectTo) {
        window.location.assign(redirectTo);
      } else {
        router.refresh();
      }
    } catch (err) {
      setError(err instanceof ActionError ? err.message : "Could not reach the service. Try again.");
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  return (
    <form method="post" className={compact ? "action-form compact" : "action-form"} aria-busy={!ready || pending} onSubmit={submit}>
      <fieldset disabled={!ready || pending}>
        {children}
        <button className={primary ? "button primary" : "button"} type="submit">{pending ? "Working…" : label}</button>
      </fieldset>
      {error && <p className="message error" role="alert">{error}</p>}
      {message && <p className="message" role="status">{message}</p>}
    </form>
  );
}

export function MintCredential({ agentId }: { agentId: string }) {
  const router = useRouter();
  const ready = useFormReady();
  const [token, setToken] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const inFlight = useRef(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current || token) return;
    inFlight.current = true;
    setPending(true);
    setError("");
    try {
      const response = await mutate({ path: `/agents/${agentId}/credentials` }, new FormData());
      const data = await response.json() as { token: string };
      setToken(data.token);
      router.refresh();
    } catch (err) {
      setError(err instanceof ActionError ? err.message : "Could not retrieve the credential. Check the credential list before retrying.");
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  if (token) return <div className="notice">
    <label className="field">
      MCP credential
      <input readOnly value={token} spellCheck={false} autoComplete="off" onFocus={(event) => event.target.select()} />
    </label>
    <p role="status">Copy this credential now and store it locally. It is shown once.</p>
    <button className="button" onClick={() => setToken("")}>Hide credential</button>
  </div>;

  return <form method="post" aria-busy={!ready || pending} onSubmit={submit}>
    <button className="button primary" disabled={!ready || pending}>{pending ? "Generating…" : "Generate credential"}</button>
    {error && <p className="message error" role="alert">{error}</p>}
  </form>;
}
