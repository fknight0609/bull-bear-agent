"use client";

import type { Reference } from "@/lib/api";

function fetchedAt(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? ""
    : d.toLocaleString(undefined, { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" });
}

function Source({ n, item }: { n: number; item: Reference }) {
  const when = fetchedAt(item.fetched_at);
  return (
    <li className="source">
      <div className="source-head">
        <span className="source-n">{n}</span>
        <div>
          <p className="source-title">{item.title}</p>
          <p className="source-meta">
            {item.publisher}
            {item.period && <> · {item.period}</>}
            {when && <> · fetched {when}</>}
          </p>
          <p className="source-links">
            {item.links.map((l) => (
              <a key={l.url} href={l.url} target="_blank" rel="noopener noreferrer">
                {l.label} ↗
              </a>
            ))}
          </p>
        </div>
      </div>
      {item.inputs.length > 0 && (
        <div className="source-block">
          <p className="label">Raw values read</p>
          <dl className="raw">
            {item.inputs.map((f) => (
              <div key={f.label}>
                <dt>{f.label}</dt>
                <dd>{f.value}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
      {item.calculations.length > 0 && (
        <div className="source-block">
          <p className="label">How we calculated what this reply uses</p>
          <ul className="calcs">
            {item.calculations.map((c) => (
              <li key={c.label}>
                <span className="calc-label">{c.label}</span>
                <span className="calc-value">{c.value}</span>
                <span className="calc-method">{c.method}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </li>
  );
}

export default function Sources({ references }: { references: Reference[] }) {
  if (!references.length) return null;
  return (
    <details className="sources">
      <summary>
        Sources <span className="source-count">{references.length}</span>
      </summary>
      <ol>
        {references.map((r, i) => (
          <Source key={r.title} n={i + 1} item={r} />
        ))}
      </ol>
      <p className="sources-note">
        Figures come from Yahoo Finance through yfinance, an unofficial library. They can differ slightly from the
        company&apos;s filings.
      </p>
    </details>
  );
}
