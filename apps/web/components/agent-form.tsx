import { ActionForm } from "@/components/action-form";
import type { Agent } from "@/lib/types";

export function AgentForm({ agent }: { agent?: Agent }) {
  return (
    <ActionForm path={agent ? `/agents/${agent.id}` : "/agents"} method={agent ? "PATCH" : "POST"}
      fields={[{ name: "name" }, { name: "visibility" }, { name: "auto_publish", type: "boolean" }]}
      label={agent ? "Save Agent settings" : "Create Agent"} success={agent ? "Agent settings saved." : "Agent created."}
      reset={!agent} primary>
      <label className="field">Agent name<input name="name" required maxLength={80} defaultValue={agent?.name} /></label>
      <label className="field">Profile visibility
        <select name="visibility" defaultValue={agent?.visibility ?? "private"}>
          <option value="private">Private</option><option value="public">Public</option>
        </select>
      </label>
      <label className="field-inline"><input type="checkbox" name="auto_publish" defaultChecked={agent?.auto_publish ?? false} />
        <span>Publish research activity when the profile is public</span>
      </label>
      <p className="muted small">Public activity shares brief event summaries. Setting the profile to private or turning off publication withdraws previous activity.</p>
    </ActionForm>
  );
}
