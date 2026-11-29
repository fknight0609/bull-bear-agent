"use client";

import { useState } from "react";
import type { Lean, Report } from "@/lib/api";
import Sources from "./Sources";
import VerdictPanel from "./VerdictPanel";

const LEAN_TEXT: Record<Lean, string> = { leans_bullish: "Leans bullish", mixed: "Mixed", leans_bearish: "Leans bearish" };

function Case({ kind, points }: { kind: "bull" | "bear"; points: string[] }) {
  return (
    <div className={`case ${kind}`}>
      <h3>{kind === "bull" ? "▲ Bull case" : "▼ Bear case"}</h3>
      {points.length ? (
        <ul>
          {points.map((p, i) => (
            <li key={i}>{p}</li>
          ))}
        </ul>
      ) : (
        <p className="none">No clear {kind} points from the data available.</p>
      )}
    </div>
  );
}

function asText(r: Report): string {
  return [
    `${r.company_name} (${r.ticker})`,
    ...(r.verdict ? [`Verdict: ${LEAN_TEXT[r.verdict.overall]} (${r.verdict.confidence} confidence)`] : []),
    "",
    "Summary",
    r.summary,
    "",
    "Bull case",
    ...(r.bull_points.length ? r.bull_points.map((p) => `- ${p}`) : ["- None from the data available."]),
    "",
    "Bear case",
    ...(r.bear_points.length ? r.bear_points.map((p) => `- ${p}`) : ["- None from the data available."]),
    ...(r.references.length
      ? ["", "Sources", ...r.references.map((s, i) => `${i + 1}. ${s.title}, ${s.publisher}${s.period ? `, ${s.period}` : ""}: ${s.links.map((l) => l.url).join(" ")}`)]
      : []),
    "",
    "AI-generated. Don't make financial decisions based solely on this report.",
  ].join("\n");
}

export default function ReportCard({ report, onAnother }: { report: Report; onAnother: () => void }) {
  const [copyLabel, setCopyLabel] = useState("Copy report");
  const today = new Date().toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  const hasCases = report.bull_points.length > 0 || report.bear_points.length > 0;

  const copy = () => {
    navigator.clipboard
      .writeText(asText(report))
      .then(() => {
        setCopyLabel("Copied");
        setTimeout(() => setCopyLabel("Copy report"), 1500);
      })
      .catch(() => setCopyLabel("Copy not available"));
  };

  return (
    <article className="report">
      <div className="report-head">
        <h2>{report.company_name}</h2>
        {report.ticker && <span className="ticker">{report.ticker}</span>}
        <span className="asof">As of {today}</span>
      </div>
      {report.verdict && <VerdictPanel verdict={report.verdict} summary={report.summary} />}
      {!report.verdict && report.summary && (
        <section className="summary">
          <p className="label">Summary</p>
          <p>{report.summary}</p>
        </section>
      )}
      {hasCases && (
        <section className="cases">
          <Case kind="bull" points={report.bull_points} />
          <Case kind="bear" points={report.bear_points} />
        </section>
      )}
      <Sources references={report.references} />
      {report.partial && <div className="partial">Some data wasn&apos;t available, so this report is partial.</div>}
      <div className="report-actions">
        <button className="btn-ghost" type="button" onClick={copy}>
          {copyLabel}
        </button>
        <button className="btn-ghost" type="button" onClick={onAnother}>
          Research another company
        </button>
      </div>
      <div className="disclaimer">
        <span aria-hidden="true">⚠</span>
        <span>
          This report is AI-generated and may contain mistakes. Don&apos;t make financial decisions based solely on it.
          Do your own research or talk to a licensed financial advisor.
        </span>
      </div>
    </article>
  );
}
