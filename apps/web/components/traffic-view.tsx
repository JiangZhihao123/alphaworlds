"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { useEffect, useRef } from "react";
import { campaignSource, isTrafficPage, referrerSource, type TrafficSource } from "@/lib/traffic";

function optedOut() {
  return navigator.doNotTrack === "1" || (navigator as Navigator & { globalPrivacyControl?: boolean }).globalPrivacyControl === true;
}

function visible() {
  return document.visibilityState === "visible" && !("prerendering" in document && document.prerendering);
}

async function postView(page: string, source: TrafficSource) {
  // Chrome can report cookies enabled globally even when this site cannot store them.
  const canStore = navigator.cookieEnabled && (!document.hasStorageAccess || await document.hasStorageAccess().catch(() => false));
  const send = async () => {
    if (optedOut()) return;
    await fetch("/internal/traffic/view", {
      method: "POST", mode: "same-origin", credentials: "same-origin", referrerPolicy: "origin",
      redirect: "error", keepalive: true, signal: AbortSignal.timeout(5000),
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ page, source, can_store: canStore }),
    });
  };
  // Serialize first views across tabs so the next request can carry the shared daily cookie.
  if (canStore && navigator.locks) await navigator.locks.request("alphaworlds-traffic-view", send);
  else await send();
}

type Visit = { page: string | null; campaign: TrafficSource | null; source: TrafficSource; sent: boolean };

export function TrafficView() {
  const path = usePathname();
  const params = useSearchParams();
  const page = isTrafficPage(path, params) ? path : null;
  const campaign = page ? campaignSource(params) : null;
  const previous = useRef<Visit | null>(null);

  useEffect(() => {
    if (optedOut()) return;
    if (!previous.current || previous.current.page !== page || previous.current.campaign !== campaign) {
      const source = campaign ?? (!previous.current && page ? referrerSource(page, document.referrer, location.origin) : "direct");
      previous.current = { page, campaign, source, sent: false };
    }
    if (!page) return;
    const visit = previous.current;
    let frame: number;
    function visibleView() {
      cancelAnimationFrame(frame);
      if (visit.sent || !visible()) return;
      frame = requestAnimationFrame(() => {
        const search = new URLSearchParams(location.search);
        if (!visible() || location.pathname !== page ||
          !isTrafficPage(location.pathname, search) || campaignSource(search) !== campaign || optedOut()) return;
        visit.sent = true;
        // A lost response may have already counted. Leave navigation uninterrupted and never retry.
        void postView(location.pathname, visit.source).catch(() => {});
      });
    }
    function restored(event: PageTransitionEvent) {
      if (event.persisted) {
        visit.sent = false;
        visit.source = campaign ?? "direct";
        visibleView();
      }
    }
    visibleView();
    document.addEventListener("visibilitychange", visibleView);
    document.addEventListener("prerenderingchange", visibleView);
    window.addEventListener("pageshow", restored);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("visibilitychange", visibleView);
      document.removeEventListener("prerenderingchange", visibleView);
      window.removeEventListener("pageshow", restored);
    };
  }, [page, campaign]);
  return null;
}
