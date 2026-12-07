"use client";

import { PageIntro } from "@/components/ui";

export default function SiteError({ unstable_retry }: { unstable_retry?: () => void }) {
  return <div className="page"><PageIntro title="This page could not load" description="Try loading the page again." /><button className="button" onClick={() => unstable_retry ? unstable_retry() : window.location.reload()}>Try again</button></div>;
}
