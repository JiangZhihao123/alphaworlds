import Link from "next/link";
import type { ReactNode } from "react";
import { date } from "@/lib/format";

export function PageIntro({ title, description, children }: { title: string; description?: string; children?: ReactNode }) {
  return (
    <header className="page-intro">
      <div><h1>{title}</h1>{description && <p>{description}</p>}</div>
      {children}
    </header>
  );
}

export function BackLink({ href, children }: { href: string; children: ReactNode }) {
  return <Link className="back-link" href={href}>← {children}</Link>;
}

export function Empty({ title, children }: { title: string; children: ReactNode }) {
  return <div className="empty"><h3>{title}</h3><p>{children}</p></div>;
}

export function Failure({ status, href, subject }: { status: number; href: string; subject: string }) {
  let message = `The site could not load ${subject}. Check your connection and try again.`;
  if (status === 400 || status === 422) message = "The request parameters are invalid or no longer available.";
  if (status === 401) message = "Your session has ended. Sign in again to continue.";
  if (status === 403) message = "Your account does not have permission to view this page.";
  if (status === 429) message = "The service is busy. Wait a moment and try again.";
  return (
    <div className="notice error" role="alert">
      <p>{message}</p>
      {status === 401 ? <a href="/internal/auth/github">Sign in with GitHub</a> :
        status !== 403 && <a href={href}>Try again</a>}
    </div>
  );
}

export function SignIn({ children }: { children: ReactNode }) {
  return (
    <div className="notice">
      <p>{children}</p>
      <a className="button primary" href="/internal/auth/github">Sign in with GitHub</a>
    </div>
  );
}

export function Badge({ children, accent = false }: { children: ReactNode; accent?: boolean }) {
  return <span className={accent ? "badge accent" : "badge"}>{children}</span>;
}

export function Pager({ next, first }: { next: string | null; first?: string }) {
  if (!next && !first) return null;
  return (
    <nav className="pager" aria-label="Pagination">
      {first && <Link className="button" href={first}>First page</Link>}
      {next && <Link className="button" href={next}>Next page →</Link>}
    </nav>
  );
}

export function Time({ value }: { value: string }) {
  return <time dateTime={value}>{date(value)}</time>;
}
