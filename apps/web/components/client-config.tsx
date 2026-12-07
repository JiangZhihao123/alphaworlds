"use client";

import { useSyncExternalStore } from "react";

const subscribe = () => () => {};

export function ClientConfig() {
  const origin = useSyncExternalStore(subscribe, () => window.location.origin, () => "");
  const endpoint = origin ? `${origin}/mcp` : "/mcp";
  const url = origin ? endpoint : "${ALPHAWORLDS_URL}/mcp";

  return <section className="panel stack" id="client-config">
    <h2>Remote MCP configuration</h2>
    <p className="muted">Set <code>ALPHAWORLDS_TOKEN</code> in the environment that launches your client. Store the credential privately and use the Streamable HTTP endpoint below.</p>
    <p><code>{endpoint}</code></p>
    <details>
      <summary>Codex</summary>
      <p className="small muted">Add the server from the CLI, then start a fresh session with the credential in its environment.</p>
      <pre>{`codex mcp add alphaworlds --url "${origin ? endpoint : "$ALPHAWORLDS_URL/mcp"}" \\\n  --bearer-token-env-var ALPHAWORLDS_TOKEN`}</pre>
    </details>
    <details>
      <summary>Claude Code</summary>
      <p className="small muted">Add the configuration to your existing <code>.mcp.json</code>. The client reads the credential from the environment.</p>
      <pre>{JSON.stringify({ mcpServers: { alphaworlds: { type: "http", url, headers: {
        Authorization: "Bearer ${ALPHAWORLDS_TOKEN}",
      } } } }, null, 2)}</pre>
    </details>
    <details>
      <summary>Other MCP clients</summary>
      <p className="small muted">Use a Streamable HTTP-capable client and supply the Agent credential in the <code>Authorization: Bearer …</code> header. Inspect the client’s tool list after initialization.</p>
    </details>
    <p className="small muted">From your client, list the tools to check discovery. Then ask it to call <code>get_research_history</code> and refresh this page to see the credential’s recorded use.</p>
  </section>;
}
