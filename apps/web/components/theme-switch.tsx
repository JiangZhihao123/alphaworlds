"use client";

import { useSyncExternalStore } from "react";

const change = "alphaworlds-theme-change";
const key = "alphaworlds-theme";

function subscribe(callback: () => void) {
  function sync(event: StorageEvent) {
    if (event.key === key || event.key === null) {
      document.documentElement.dataset.theme = event.newValue === "dark" ? "dark" : "light";
      callback();
    }
  }
  window.addEventListener(change, callback);
  window.addEventListener("storage", sync);
  return () => {
    window.removeEventListener(change, callback);
    window.removeEventListener("storage", sync);
  };
}

export function ThemeSwitch() {
  const dark = useSyncExternalStore(subscribe, () => document.documentElement.dataset.theme === "dark", () => false);
  function toggle() {
    const theme = dark ? "light" : "dark";
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem(key, theme);
    } catch {
      // The current document can still change theme when storage is disabled.
    }
    window.dispatchEvent(new Event(change));
  }
  return (
    <button className="theme-switch" type="button" aria-label="Dark mode" aria-pressed={dark} onClick={toggle}>
      <span className="theme-icon" aria-hidden="true" />
    </button>
  );
}
