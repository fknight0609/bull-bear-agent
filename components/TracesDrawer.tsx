"use client";

import { useEffect, useRef } from "react";
import type { RunTrace, TraceStep } from "@/lib/api";

export interface TracedRun {
  question: string;
  resumed: "answered" | "picked" | null;
  trace: RunTrace;
}

type GState = "ran" | "failed" | "skipped" | "idle";

const G: Record<string, { x: number; y: number; w: number; h: number; label: string; pill?: boolean }> = {
  start: { x: 190, y: 22, w: 64, h: 24, label: "START", pill: true },
  parse_query: { x: 190, y: 80, w: 132, h: 32, label: "parse_query" },
  end_user: { x: 78, y: 146, w: 128, h: 32, label: "END · ask user", pill: true },
  dispatch: { x: 282, y: 146, w: 112, h: 32, label: "dispatch" },
  price_history: { x: 66, y: 218, w: 122, h: 32, label: "price_history" },
  sector_performance: { x: 190, y: 218, w: 122, h: 32, label: "sector_perf" },
  financials: { x: 314, y: 218, w: 122, h: 32, label: "financials" },
  synthesize: { x: 190, y: 290, w: 132, h: 32, label: "synthesize" },
  end: { x: 190, y: 346, w: 64, h: 24, label: "END", pill: true },
};

const EDGES: [string, string, boolean][] = [
  ["start", "parse_query", false],
  ["parse_query", "end_user", true],
  ["parse_query", "dispatch", true],
  ["dispatch", "price_history", true],
  ["dispatch", "sector_performance", true],
  ["dispatch", "financials", true],
  ["price_history", "synthesize", false],
  ["sector_performance", "synthesize", false],
  ["financials", "synthesize", false],
  ["synthesize", "end", false],
];

function nodeStates(trace: RunTrace): Record<string, GState> {
  const states: Record<string, GState> = { start: "ran", ...trace.nodes };
  states[trace.ended === "report" ? "end" : "end_user"] = "ran";
  return states;
}

function Graph({ trace, onSelect }: { trace: RunTrace; onSelect: (node: string) => void }) {
  const states = nodeStates(trace);
  const st = (id: string): GState => states[id] ?? "idle";
  const live = (s: GState) => s === "ran" || s === "failed";
  const durations = Object.fromEntries(trace.steps.map((s) => [s.node, s.duration_ms]));

  return (
    <svg viewBox="0 0 380 372" role="img" aria-label="Graph of the nodes this run invoked">
      <defs>
        <marker id="arrOn" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
          <path d="M0 0 8 4 0 8z" fill="var(--accent)" />
        </marker>
        <marker id="arrOff" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
          <path d="M0 0 8 4 0 8z" fill="var(--line)" />
        </marker>
      </defs>
      {EDGES.map(([a, b, cond]) => {
        const A = G[a];
        const B = G[b];
        const y1 = A.y + A.h / 2;
        const y2 = B.y - B.h / 2 - 3;
        const my = (y1 + y2) / 2;
        const on = live(st(a)) && live(st(b));
        return (
          <path
            key={`${a}-${b}`}
            d={`M${A.x} ${y1} C${A.x} ${my} ${B.x} ${my} ${B.x} ${y2}`}
            fill="none"
            stroke={on ? "var(--accent)" : "var(--line)"}
            strokeWidth={on ? 2 : 1.5}
            strokeDasharray={cond ? "4 3" : undefined}
            markerEnd={`url(#${on ? "arrOn" : "arrOff"})`}
          />
        );
      })}
      {Object.entries(G).map(([id, n]) => {
        const s = st(id);
        const stroke = s === "failed" ? "var(--bear)" : s === "ran" ? "var(--accent)" : "var(--line)";
        const fill = s === "failed" ? "var(--bear-bg)" : s === "ran" ? "var(--accent-soft)" : "var(--surface)";
        const text = s === "failed" ? "var(--bear)" : s === "ran" ? "var(--fg)" : "var(--muted)";
        const ms = durations[id];
        const select = () => onSelect(id);
        return (
          <g
            key={id}
            className="g-node"
            tabIndex={0}
            role="button"
            aria-label={`${n.label}: ${s}`}
            onClick={select}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                select();
              }
            }}
          >
            <rect
              x={n.x - n.w / 2}
              y={n.y - n.h / 2}
              width={n.w}
              height={n.h}
              rx={n.pill ? n.h / 2 : 7}
              fill={fill}
              stroke={stroke}
              strokeWidth={live(s) ? 2 : 1.5}
              strokeDasharray={s === "skipped" ? "3 3" : undefined}
            />
            <text x={n.x} y={n.y + 4} textAnchor="middle" fill={text}>
              {n.label}
            </text>
            {s === "skipped" && (
              <text x={n.x} y={n.y + n.h / 2 + 13} textAnchor="middle" fill="var(--muted)" style={{ fontSize: 9.5 }}>
                not chosen
              </text>
            )}
            {s === "failed" && (
              <text x={n.x} y={n.y + n.h / 2 + 13} textAnchor="middle" fill="var(--bear)" style={{ fontSize: 9.5 }}>
                error
              </text>
            )}
            {ms !== undefined && live(s) && !n.pill && (
              <text x={n.x + n.w / 2 - 4} y={n.y - n.h / 2 - 4} textAnchor="end" fill="var(--muted)" style={{ fontSize: 9.5 }}>
                {ms} ms
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}

function pretty(text: string): string {
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}

function prettyVariables(vars: Record<string, string>): string {
  const parsed = Object.fromEntries(
    Object.entries(vars).map(([k, v]) => {
      try {
        const value = JSON.parse(v);
        return [k, typeof value === "object" && value !== null ? value : v];
      } catch {
        return [k, v];
      }
    }),
  );
  return JSON.stringify(parsed, null, 2);
}

function Step({ step, index }: { step: TraceStep; index: number }) {
  const isModel = step.llm_calls.length > 0;
  const badge = step.error ? (
    <span className="badge err">Error</span>
  ) : isModel ? (
    <span className="badge llm">Model</span>
  ) : (
    <span className="badge tool">Tool</span>
  );
  return (
    <details className="tstep" data-node={step.node} open={isModel || !!step.error}>
      <summary>
        <span className="idx">{index + 1}</span>
        <span className="node">{step.node}</span>
        {badge}
        <span className="ms">{step.duration_ms} ms</span>
      </summary>
      <div className="tbody">
        {!isModel && <p className="note">No model call in this step.</p>}
        {step.llm_calls.map((call, i) => (
          <div className="llm-call" key={i}>
            <div>
              <div className="k">
                Prompt · {Math.round(call.seconds * 1000)} ms
              </div>
              <div className="file">src/prompts/{call.prompt}</div>
            </div>
            <div>
              <div className="k">Sent to the model</div>
              <pre>{prettyVariables(call.variables)}</pre>
            </div>
            <div>
              <div className="k">Model said</div>
              <pre className="said">{pretty(call.response)}</pre>
            </div>
          </div>
        ))}
        {step.error && (
          <div>
            <div className="k">Error</div>
            <pre className="error">{step.error}</pre>
          </div>
        )}
        <div>
          <div className="k">Returned to the graph state</div>
          <pre>{JSON.stringify(step.output, null, 2)}</pre>
        </div>
      </div>
    </details>
  );
}

export default function TracesDrawer({ run, onClose }: { run: TracedRun | null; onClose: () => void }) {
  const bodyRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const select = (node: string) => {
    const el = bodyRef.current?.querySelector<HTMLDetailsElement>(`.tstep[data-node="${node}"]`);
    if (!el) return;
    el.open = true;
    el.scrollIntoView({ behavior: "smooth", block: "start" });
    el.classList.add("flash");
    setTimeout(() => el.classList.remove("flash"), 1200);
  };

  const trace = run?.trace;
  const modelCalls = trace ? trace.steps.reduce((n, s) => n + s.llm_calls.length, 0) : 0;

  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className="drawer" aria-label="Traces">
        <div className="drawer-head">
          <h2>Traces</h2>
          <span className="spacer" />
          <button ref={closeRef} className="btn-ghost" type="button" onClick={onClose}>
            Close
          </button>
          <div className="sub">How the agent answered your last message: which steps ran, and what the model said at each one.</div>
        </div>
        <div className="drawer-body" ref={bodyRef}>
          {!run || !trace ? (
            <p className="empty">Nothing here yet. Ask about a company and the steps behind the answer will appear here.</p>
          ) : (
            <>
              <div className="run-meta">
                <span>
                  Message <b>&ldquo;{run.question}&rdquo;</b>
                </span>
                <span>
                  Model calls <b>{modelCalls}</b>
                </span>
                <span>
                  Total time <b>{(trace.total_ms / 1000).toFixed(1)} s</b>
                </span>
                {run.resumed === "answered" && (
                  <span>
                    <b>Resumed</b> after you answered a follow-up
                  </span>
                )}
                {run.resumed === "picked" && (
                  <span>
                    <b>Resumed</b> after you picked a match
                  </span>
                )}
              </div>
              <section>
                <p className="label">Graph</p>
                <div className="graph-wrap">
                  <Graph trace={trace} onSelect={select} />
                  <div className="legend">
                    <span>
                      <i style={{ borderColor: "var(--accent)", background: "var(--accent-soft)" }} />
                      Ran
                    </span>
                    <span>
                      <i style={{ borderColor: "var(--bear)", background: "var(--bear-bg)" }} />
                      Failed
                    </span>
                    <span>
                      <i style={{ borderColor: "var(--line)", borderStyle: "dashed" }} />
                      Not chosen
                    </span>
                    <span>
                      <i style={{ borderColor: "var(--line)" }} />
                      Not reached
                    </span>
                    <span>Dashed arrow: conditional edge</span>
                  </div>
                </div>
              </section>
              <section>
                <p className="label">Trace</p>
                <div className="trace">
                  {trace.steps.map((s, i) => (
                    <Step key={`${s.node}-${i}`} step={s} index={i} />
                  ))}
                  <details className="tstep" data-node={trace.ended === "report" ? "end" : "end_user"}>
                    <summary>
                      <span className="idx">{trace.steps.length + 1}</span>
                      <span className="node">END</span>
                      <span className="badge end">End</span>
                    </summary>
                    <div className="tbody">
                      <p className="note">
                        {trace.ended === "report"
                          ? "The graph finished after synthesize and the report was shown."
                          : "The graph ended after parse_query. The question, the list of matches or the not-found message was shown, and your next reply starts a new run."}
                      </p>
                    </div>
                  </details>
                </div>
              </section>
            </>
          )}
        </div>
      </aside>
    </>
  );
}
