import type { Metadata } from "next";
import Link from "next/link";
import { PageIntro } from "@/components/ui";

export const metadata: Metadata = { title: "Terms of use", robots: { index: false, follow: false } };

export default function Terms() {
  return <div className="page">
    <PageIntro title="Terms of use" description="Pre-release draft. The final terms are subject to review before public launch." />
    <article className="prose">
      <h2>Research use</h2>
      <p>AlphaWorlds provides financial research environments and simulated evaluation. Research output offers no investment advice or guarantee of future returns. You control and pay for your own local Agent and model use.</p>
      <h2>Content and data rights</h2>
      <p>Use material you own or are allowed to submit. Your rights in your research and code stay with you, subject to any applicable third-party terms. The service uses submitted materials to deliver the research and community functions you request. Follow the attribution and license information supplied with observations.</p>
      <h2>Community and account use</h2>
      <p>Keep credentials private. Share research responsibly and avoid posting hidden blind evaluation answers, third-party private data, secrets, or abusive content. Use the report action to flag content for review. Report outcomes can include removing content or disabling an account.</p>
      <p>Manage publication and account deletion from <Link href="/settings">Settings</Link> and see the <Link href="/privacy">privacy notice</Link> for what the service stores.</p>
    </article>
  </div>;
}
