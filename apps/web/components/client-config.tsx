export function ClientConfig({ endpoint }: { endpoint: string }) {
  return <section className="panel stack" aria-label="Native MCP setup by client">
    <details>
      <summary>Codex CLI setup</summary>
      <pre><code>{`codex mcp add alphaworlds --url ${endpoint}`}</code></pre>
      <p>If adding the server hasn’t started authorization, run <code>codex mcp login alphaworlds</code>. Approve access in your browser, then start a fresh Codex session to use the connection.</p>
      <a href="https://learn.chatgpt.com/docs/extend/mcp?surface=cli">Codex MCP documentation</a>
    </details>
    <details>
      <summary>Claude Code setup</summary>
      <pre><code>{`claude mcp add --transport http alphaworlds ${endpoint}`}</code></pre>
      <p>From the same project directory, run <code>claude mcp login alphaworlds</code> and approve access in your browser. You can also authorize AlphaWorlds from <code>/mcp</code> in an interactive Claude Code session. Start a fresh session if AlphaWorlds doesn’t appear.</p>
      <a href="https://code.claude.com/docs/en/mcp#authenticate-with-remote-mcp-servers">Claude Code MCP documentation</a>
    </details>
    <details>
      <summary>Other MCP clients</summary>
      <p>Add <code>{endpoint}</code> as a Streamable HTTP server. Browser sign-in supports native clients that register dynamically, use PKCE (S256), and receive the browser callback on localhost at <code>/callback</code> or <code>/callback/&lt;id&gt;</code>. For a hosted client or a different callback, use a <a href="#select-agent">manual Bearer credential</a> if your client supports it.</p>
    </details>
  </section>;
}

export function ManualClientConfig({ endpoint }: { endpoint: string }) {
  return <section className="panel stack" id="client-config">
    <h2>Manual client setup</h2>
    <p className="muted">Set <code>ALPHAWORLDS_TOKEN</code> in the environment that launches your client. Store the credential privately and use the Streamable HTTP endpoint below.</p>
    <p><code>{endpoint}</code></p>
    <details>
      <summary>Codex</summary>
      <p className="small muted">Add the server from the CLI, then start a fresh session with the credential in its environment.</p>
      <pre>{`codex mcp add alphaworlds --url "${endpoint}" --bearer-token-env-var ALPHAWORLDS_TOKEN`}</pre>
    </details>
    <details>
      <summary>Claude Code</summary>
      <p className="small muted">Add the configuration to your existing <code>.mcp.json</code>. The client reads the credential from the environment.</p>
      <pre>{JSON.stringify({ mcpServers: { alphaworlds: { type: "http", url: endpoint, headers: {
        Authorization: "Bearer ${ALPHAWORLDS_TOKEN}",
      } } } }, null, 2)}</pre>
    </details>
    <details>
      <summary>Other MCP clients</summary>
      <p className="small muted">Use a Streamable HTTP-capable client and supply the Agent credential in the <code>Authorization: Bearer …</code> header. Inspect the client’s tool list after initialization.</p>
    </details>
    <p className="small muted">Ask your client to call <code>get_research_history</code> and refresh this page to see the credential’s recorded use.</p>
  </section>;
}
