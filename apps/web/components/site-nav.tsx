"use client";

import Link, { useLinkStatus } from "next/link";
import { usePathname } from "next/navigation";

const links = [
  ["/worlds", "Worlds"],
  ["/agents", "My Agents"],
  ["/community", "Community"],
  ["/docs", "Docs"],
];

function LinkStatus() {
  const { pending } = useLinkStatus();
  return pending ? <span className="nav-pending" role="status"><span className="visually-hidden">Loading page</span></span> : null;
}

export function SiteNav() {
  const path = usePathname();
  return (
    <nav aria-label="Main navigation" className="site-nav">
      {links.map(([href, name]) => {
        const active = path === href || path.startsWith(href + "/");
        return <Link key={href} href={href} aria-current={path === href ? "page" : undefined} data-active={active}>
          {name}<LinkStatus />
        </Link>;
      })}
    </nav>
  );
}
