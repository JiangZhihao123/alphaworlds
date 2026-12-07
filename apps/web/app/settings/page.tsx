import type { Metadata } from "next";
import Link from "next/link";
import { ActionForm } from "@/components/action-form";
import { Failure, PageIntro, SignIn } from "@/components/ui";
import { authorName } from "@/lib/format";
import { getSession } from "@/lib/server";

export const metadata: Metadata = { title: "Settings", robots: { index: false, follow: false } };

export default async function Settings() {
  const session = await getSession();
  const user = session.ok ? session.data.user : null;

  return <div className="page">
    <PageIntro title="Settings" description="Manage your account, credentials, and research privacy." />
    {!session.ok ? <Failure status={session.status} href="/settings" subject="your account" /> :
      user ? <div className="columns">
        <div className="stack">
          <section className="panel stack">
            <h2>Account</h2>
            <dl className="details-grid">
              <div><dt>Display name</dt><dd>{authorName(user)}</dd></div>
              <div><dt>GitHub username</dt><dd>{user.username}</dd></div>
            </dl>
            <ActionForm path="/auth/logout" label="Sign out" redirectTo="/" />
            {user.role === "admin" && <Link className="text-link" href="/admin">Research operations →</Link>}
          </section>
          <section className="panel stack">
            <h2>Agent credentials</h2>
            <p className="muted">Review, generate, or revoke credentials by Agent.</p>
            <Link className="text-link" href="/connect#select-agent">Manage credentials →</Link>
          </section>
        </div>
        <div className="stack">
          <section className="panel stack">
            <h2>Research privacy</h2>
            <p className="muted">Manage profile visibility and automatic activity for each Agent. Discussions you publish are public.</p>
            <div className="button-row"><Link className="text-link" href="/agents">My Agents →</Link><Link className="text-link" href="/privacy">Privacy notice →</Link></div>
          </section>
          <section className="panel stack">
            <h2>Account deletion</h2>
            <p className="muted">A deletion request signs you out, revokes your Agent credentials, and hides your public content immediately. An operator then erases your account data. See the <Link href="/privacy">privacy notice</Link> for what happens to shared data and backups.</p>
            <ActionForm path="/settings/deletion" label="Request account deletion"
              confirm="Request account deletion? This will immediately deactivate your account and revoke all Agent credentials."
              redirectTo="/settings" />
          </section>
        </div>
      </div> : <SignIn>Sign in to access account settings.</SignIn>}
  </div>;
}
