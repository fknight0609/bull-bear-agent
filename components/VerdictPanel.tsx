"use client";

import type { HorizonView, Lean, Verdict } from "@/lib/api";

const LEAN_LABEL: Record<Lean, string> = {
  leans_bullish: "Leans bullish",
  mixed: "Mixed",
  leans_bearish: "Leans bearish",
};
const LEAN_ICON: Record<Lean, string> = { leans_bullish: "▲", mixed: "◆", leans_bearish: "▼" };
const CONFIDENCE: Record<Verdict["confidence"], string> = {
  high: "High confidence",
  medium: "Medium confidence",
  low: "Low confidence",
};
const SCORE_ICON = { 1: "+", 0: "·", [-1]: "−" } as const;

function Horizon({ title, view }: { title: string; view: HorizonView }) {
  return (
    <div className="horizon">
      <div className="horizon-head">
        <span className="horizon-title">{title}</span>
        <span className={`lean-chip ${view.lean}`}>
          {LEAN_ICON[view.lean]} {LEAN_LABEL[view.lean]}
        </span>
      </div>
      <ul className="signals">
        {view.signals.map((s) => (
          <li key={s.key} title={s.rule}>
            <span className={`score s${s.score}`} aria-label={s.score > 0 ? "bullish" : s.score < 0 ? "bearish" : "neutral"}>
              {SCORE_ICON[s.score]}
            </span>
            <span className="sig-label">{s.label}</span>
            <span className="sig-value">{s.value}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function VerdictPanel({ verdict, summary }: { verdict: Verdict; summary: string }) {
  return (
    <section className={`verdict ${verdict.overall}`}>
      <div className="verdict-head">
        <p className="label">Verdict</p>
        <div className="verdict-line">
          <span className={`lean-big ${verdict.overall}`}>
            {LEAN_ICON[verdict.overall]} {LEAN_LABEL[verdict.overall]}
          </span>
          <span className="confidence">
            {CONFIDENCE[verdict.confidence]} · {verdict.sources} of 3 data sources
          </span>
        </div>
        {summary && <p className="verdict-summary">{summary}</p>}
        {verdict.horizons_disagree && (
          <p className="disagree">The short-term and long-term pictures point in different directions.</p>
        )}
      </div>
      <div className="horizons">
        {verdict.short_term && <Horizon title="Short term (weeks)" view={verdict.short_term} />}
        {verdict.long_term && <Horizon title="Long term (years)" view={verdict.long_term} />}
      </div>
      <p className="verdict-note">Scored by fixed rules from the fetched data, not by the AI. Hover a line to see its rule.</p>
    </section>
  );
}
