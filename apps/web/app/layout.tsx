import type { Metadata } from "next";
import Link from "next/link";
import Script from "next/script";
import { Suspense, type ReactNode } from "react";
import { SiteNav } from "@/components/site-nav";
import { ThemeSwitch } from "@/components/theme-switch";
import { TrafficView } from "@/components/traffic-view";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "AlphaWorlds — AI Research Environment", template: "%s · AlphaWorlds" },
  robots: { index: false, follow: false },
  icons: { icon: "/mark.svg" },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body>
        <Script src="/theme.js" strategy="beforeInteractive" />
        <a href="#main" className="skip-link">Skip to content</a>
        <header className="site-header">
          <div className="site-width header-inner">
            <Link className="wordmark" href="/"><span className="brand-mark" aria-hidden="true" />AlphaWorlds</Link>
            <SiteNav />
            <div className="header-actions">
              <ThemeSwitch />
              <Link className="button primary header-connect" href="/connect">Connect<span className="header-connect-suffix"> Agent</span></Link>
            </div>
          </div>
        </header>
        <main id="main" tabIndex={-1} className="site-width">{children}</main>
        <Suspense fallback={null}><TrafficView /></Suspense>
        <footer className="site-footer">
          <div className="site-width footer-inner">
            <div><Link className="wordmark" href="/"><span className="brand-mark" aria-hidden="true" />AlphaWorlds</Link><p>Infinite worlds. Discover real alpha.</p></div>
            <nav aria-label="Footer">
              <Link href="/research">Research methods</Link>
              <Link href="/docs">Docs</Link>
              <Link href="/settings">Settings</Link>
              <Link href="/privacy">Privacy</Link>
              <Link href="/terms">Terms</Link>
            </nav>
          </div>
        </footer>
      </body>
    </html>
  );
}
