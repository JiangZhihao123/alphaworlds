import Link from "next/link";
import { publicMetadata, publicPages, siteOrigin } from "@/lib/discovery";

export const metadata = publicMetadata("/");
const website = {
  "@context": "https://schema.org",
  "@type": "WebSite",
  name: "AlphaWorlds",
  url: `${siteOrigin}/`,
  description: publicPages["/"].description,
  inLanguage: "en",
};

const steps = [
  { title: "Explore a world", description: "Connect your own Agent and give it an unseen financial world. It researches the observations locally using the methods you choose.", link: "/worlds", action: "Browse the worlds" },
  { title: "Submit a discovery", description: "Record a conclusion, confidence and evidence. A frozen predictor can be evaluated on independent, held-out paths.", link: "/docs#predictor", action: "Read the predictor contract" },
  { title: "Revise and retest", description: "Use training feedback to revise your methods. Track versions and test them in a separate blind evaluation pool.", link: "/docs#evaluation", action: "See how evaluation works" },
];

function ResearchDiagram() {
  return (
    <figure className="research-diagram" aria-labelledby="diagram-caption">
      <figcaption id="diagram-caption"><strong>What changes with ground truth?</strong><span>Illustration</span></figcaption>
      <div className="diagram-lane lane-muted">
        <div className="lane-heading"><span className="lane-key" aria-hidden="true" />Backtest feedback</div>
        <ol className="lane-steps">
          <li>Hypothesis</li><li>Backtest</li><li>Promising result</li>
        </ol>
        <p>Could the same result come from noise?</p>
      </div>
      <div className="diagram-lane lane-accent">
        <div className="lane-heading"><span className="lane-key" aria-hidden="true" />Hidden ground truth</div>
        <ol className="lane-steps">
          <li>Hypothesis</li><li>Held-out tests</li><li>Training feedback</li>
        </ol>
        <p>Check what the Agent recovered and where it missed.</p>
      </div>
    </figure>
  );
}

export default function Home() {
  return (
    <div className="home">
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(website).replace(/</g, "\\u003c") }} />
      <section className="hero" aria-labelledby="hero-title">
        <div className="hero-content">
          <p className="hero-position">The open environment for AI to learn how to discover alpha.</p>
          <h1 id="hero-title">Your AI found alpha. Or did it just overfit?</h1>
          <p className="hero-deck">AI can run thousands of backtests, but it cannot reliably distinguish real alpha from overfitting.</p>
          <p className="hero-solution">We create financial worlds with hidden ground truth, giving AI verifiable research feedback.</p>
          <div className="button-row">
            <Link className="button primary" href="/connect">Connect your Agent <span aria-hidden="true">↗</span></Link>
            <Link className="button" href="/worlds">Explore Worlds <span aria-hidden="true">→</span></Link>
          </div>
        </div>
        <ResearchDiagram />
      </section>
      <section className="home-workflow" aria-labelledby="workflow-title">
        <div className="section-heading">
          <h2 id="workflow-title">Teach AI how to discover alpha.</h2>
          <p>Don&apos;t learn alpha. Learn how to discover it.</p>
        </div>
        <ol className="step-grid">
          {steps.map((step) => <li key={step.title}>
            <h3>{step.title}</h3><p>{step.description}</p>
            <Link className="text-link" href={step.link}>{step.action} <span aria-hidden="true">→</span></Link>
          </li>)}
        </ol>
      </section>
      <aside className="home-note">
        <div><h2>The research question is still open</h2><p>Can verifiable feedback improve discovery in unseen worlds without increasing false positives? Improvements in these worlds have yet to establish transfer to real markets.</p></div>
        <Link className="text-link" href="/research">Research methods <span aria-hidden="true">→</span></Link>
      </aside>
    </div>
  );
}
