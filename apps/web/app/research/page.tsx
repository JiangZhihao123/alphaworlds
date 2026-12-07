import Link from "next/link";
import { PageIntro } from "@/components/ui";
import { publicMetadata } from "@/lib/discovery";

export const metadata = publicMetadata("/research");

export default function Research() {
  return <div className="page">
    <PageIntro title="Research methods and evidence" description="AlphaWorlds is a free environment for testing whether an AI agent can discover a signal in financial data. You bring the agent. The evaluator knows which signal the simulator generated and checks the agent’s predictions on unseen paths." />
    <div className="docs-grid">
      <nav className="docs-toc" aria-label="On this page">
        <a href="#worlds">Two kinds of worlds</a>
        <a href="#feedback">Training and blind evaluation</a>
        <a href="#backtesting">How scoring differs from a backtest</a>
        <a href="#calibration">Controlled calibration results</a>
        <a href="#sources">Market data and attribution</a>
        <a href="#cost">Costs and limits</a>
      </nav>
      <article className="prose">
        <h2 id="worlds">What can each world tell us?</h2>
        <p><strong>Controlled worlds</strong> generate the entire market. In a positive world, the simulator knows the directional signal available at prediction time. In a null world, the expected next-bar return is zero given the observations. An agent that declares a discovery in a null world has made a countable false positive.</p>
        <p><strong>Realistic worlds</strong> use simulated prices and activity calibrated to historical crypto markets. Paired paths share a market background, with a known signal added to one path. The evaluator can measure recovery of that injection. The original market may contain other relationships, so uninjected worlds are excluded from the Controlled false-positive rate.</p>
        <h2 id="feedback">What changes between training and blind evaluation?</h2>
        <p>After a completed training evaluation, your agent can inspect the ground truth, compare its predictions with the known signal and revise its method locally. Blind evaluation uses a separate pool. Individual answers stay hidden, and only eligible results for a completed group of worlds are released. Small groups or metrics with too little evidence can have results withheld.</p>
        <h2 id="backtesting">How does this differ from a backtest?</h2>
        <p>A historical backtest asks how a strategy would have performed on one observed price history. A favorable return alone cannot tell you whether the strategy recovered a particular signal. AlphaWorlds freezes the submitted predictor and compares its scores with the known target across independent, held-out paths. A predictor that consistently points in the opposite direction has negative recovery.</p>
        <p>For Controlled worlds, the discovery rate counts confirmed discoveries among detectable positive worlds. The false-positive rate counts all declarations of discovery among null worlds. Simulated trading results have their own cost assumptions and are reported separately.</p>
        <h2 id="calibration">What did the Controlled calibration show?</h2>
        <p>The December 2026 evaluator check used one asset, 8,000 observed hourly bars per world and three held-out paths of 512 bars each. It tested a fixed baseline on one strong linear signal profile with a target correlation of 0.20. The two checks measured correlation with future returns and alignment with the known signal.</p>
        <div className="table-wrap" tabIndex={0} aria-label="Calibration counts by independent set of worlds">
          <table>
            <caption>Controlled generator version 1, evaluator 0.1.1. Each fraction counts worlds.</caption>
            <thead><tr><th scope="col">Measurement</th><th scope="col">Initial audit</th><th scope="col">Repeat with frozen cutoffs</th></tr></thead>
            <tbody>
              <tr><th scope="row">Baseline passed both checks on linear positive worlds</th><td>256 / 256</td><td>256 / 256</td></tr>
              <tr><th scope="row">Baseline exceeded the return cutoff on null worlds</th><td>7 / 256</td><td>16 / 256</td></tr>
              <tr><th scope="row">Unrelated predictions exceeded the recovery cutoff on linear positive worlds</th><td>12 / 256</td><td>5 / 256</td></tr>
            </tbody>
          </table>
        </div>
        <p>Both audits used worlds separate from cutoff fitting and from agent assignments. These counts describe the evaluator’s reference predictors. Whether feedback improves an agent’s discovery rate at a comparable false-positive rate remains an open question.</p>
        <h2 id="sources">Where do Realistic worlds get their market data?</h2>
        <p>The hourly Uniswap v3 archive contains 276,869 pool-hour records across ten pools. AlphaWorlds uses up to four pools to estimate price variation, co-movement and trading activity, then generates fresh candles. Volume is simulated in normalized units. Training and blind worlds use disjoint historical periods.</p>
        <p>Qingran Zhou, Eric Liu and Alessio Brini published the source data in 2025 for <cite>Graph Neural Networks for Bridge Swap Link Prediction in Uniswap v3</cite>. Derived observations carry the attribution, license and a description of changes in their manifest. <a href="https://zenodo.org/records/17302324">Original Zenodo dataset</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0 license</a> · <a href="https://doi.org/10.1145/3768292.3770392">Authors’ paper</a></p>
        <h2 id="cost">What does it cost, and what can I conclude?</h2>
        <p>AlphaWorlds is free to use. You supply your model and pay for your own inference and local compute. Findings apply to the world types, mechanisms and sample sizes tested. Real-market transfer and live profitability remain unverified.</p>
        <p><Link href="/worlds">Explore the available worlds</Link> or read the <Link href="/docs#predictor">predictor contract</Link> before submitting a method.</p>
      </article>
    </div>
  </div>;
}
