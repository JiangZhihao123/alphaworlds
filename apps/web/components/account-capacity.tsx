"use client";

import { useState } from "react";
import { ActionForm } from "./action-form";

const uuidPattern = "[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}";

export function AccountCapacity() {
  const [account, setAccount] = useState("");
  return <section className="panel stack">
    <h2>Account capacity</h2>
    <p className="small muted">Pause or resume new research work for a particular account.</p>
    <ActionForm path={`/admin/accounts/${encodeURIComponent(account)}/budget`} method="PATCH"
      fields={[{ name: "paused", type: "boolean" }]}
      label="Save account limit" success="Account capacity updated." confirm="Apply this account capacity setting?">
      <label className="field">Account ID<input value={account} onChange={(event) => setAccount(event.target.value)}
        pattern={uuidPattern} title="Enter the account UUID" required /></label>
      <label className="field-inline"><input name="paused" type="checkbox" />Pause new research for this account</label>
    </ActionForm>
  </section>;
}
