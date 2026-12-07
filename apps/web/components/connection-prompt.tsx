"use client";

import { useRef, useState, useSyncExternalStore } from "react";

const subscribe = () => () => {};

export function ConnectionPrompt({ prompt }: { prompt: string }) {
  const field = useRef<HTMLTextAreaElement>(null);
  const ready = useSyncExternalStore(subscribe, () => true, () => false);
  const [status, setStatus] = useState("");

  async function copy() {
    try {
      await navigator.clipboard.writeText(prompt);
      setStatus("Prompt copied.");
    } catch {
      field.current?.focus();
      field.current?.select();
      setStatus("Clipboard unavailable. Copy the selected prompt manually.");
    }
  }

  return <>
    <textarea className="connection-prompt" aria-label="Connection prompt" aria-describedby={ready ? "connection-copy-status" : undefined}
      readOnly rows={4} value={prompt} ref={field} />
    {ready && <div className="button-row">
      <button type="button" className="button primary" onClick={copy}>Copy prompt</button>
      <span id="connection-copy-status" className="small muted" role="status">{status}</span>
    </div>}
    <noscript><p className="small muted">Select the prompt and copy it.</p></noscript>
  </>;
}
