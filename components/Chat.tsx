"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  research,
  type AnswerCard,
  type Previous,
  type Report,
  type ResearchRequest,
  type ResearchResponse,
} from "@/lib/api";
import AnswerCardView from "./AnswerCardView";
import ReportCard from "./ReportCard";
import TracesDrawer, { type TracedRun } from "./TracesDrawer";

type Msg =
  | { id: number; kind: "user"; text: string }
  | { id: number; kind: "bot"; text: string }
  | { id: number; kind: "pick"; query: string; candidates: string[]; chosen: string | null }
  | { id: number; kind: "report"; report: Report }
  | { id: number; kind: "answer"; answer: AnswerCard };

type NewMsg = Msg extends infer M ? (M extends Msg ? Omit<M, "id"> : never) : never;

const EXAMPLES = [
  "Should I buy Nvidia?",
  "What is Costco's gross margin?",
  "How is Ford doing?",
  "Is Apple a buy?",
  "How is Apple's competitor doing?",
];

const NOT_FOUND = "I couldn't find that company. Check the spelling or try its ticker symbol.";
const NO_REPORT = "I couldn't put a report together for this company right now. Please try again in a minute.";
const FAILED = "Something went wrong on my side and I couldn't finish. Please try again.";

let nextId = 1;

function Picker({ msg, disabled, onPick }: { msg: Extract<Msg, { kind: "pick" }>; disabled: boolean; onPick: (c: string) => void }) {
  const [selected, setSelected] = useState<string | null>(null);
  const locked = disabled || msg.chosen !== null;
  return (
    <div className="msg bot">
      <div className="bubble">
        I found more than one match. Which one did you mean?
        <div className="options" role="radiogroup">
          {msg.candidates.map((c) => (
            <label className="option" key={c}>
              <input
                type="radio"
                name={`pick-${msg.id}`}
                value={c}
                disabled={locked}
                checked={(msg.chosen ?? selected) === c}
                onChange={() => setSelected(c)}
              />
              {c}
            </label>
          ))}
        </div>
        <div className="option-actions">
          <button className="btn" type="button" disabled={locked || !selected} onClick={() => selected && onPick(selected)}>
            Continue
          </button>
        </div>
      </div>
    </div>
  );
}

export default function Chat() {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [working, setWorking] = useState<string | null>(null);
  const [pending, setPending] = useState<Previous | null>(null);
  const [lastRun, setLastRun] = useState<TracedRun | null>(null);
  const [tracesOpen, setTracesOpen] = useState(false);
  const threadRef = useRef<HTMLElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    threadRef.current?.scrollTo({ top: threadRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, working]);

  const add = (...msgs: NewMsg[]) =>
    setMessages((prev) => [...prev, ...msgs.map((m) => ({ ...m, id: nextId++ }) as Msg)]);

  const handleReply = (reply: ResearchResponse, query: string) => {
    switch (reply.status) {
      case "done":
        if (reply.report) add({ kind: "report", report: reply.report });
        break;
      case "answer":
        if (reply.answer) add({ kind: "answer", answer: reply.answer });
        break;
      case "needs_answer":
        add({ kind: "bot", text: reply.question ?? "Which company did you mean?" });
        setPending(reply.previous);
        break;
      case "pick":
        add({ kind: "pick", query, candidates: reply.candidates, chosen: null });
        break;
      case "not_found":
        add({ kind: "bot", text: NOT_FOUND });
        break;
      default:
        add({ kind: "bot", text: NO_REPORT });
    }
  };

  const run = async (body: ResearchRequest, label: string, question: string, resumed: TracedRun["resumed"]) => {
    setWorking(label);
    try {
      const reply = await research(body);
      setLastRun({ question, resumed, trace: reply.trace });
      handleReply(reply, body.query);
    } catch {
      add({ kind: "bot", text: FAILED });
      if (body.previous) setPending(body.previous); // let the user retry their answer
    } finally {
      setWorking(null);
      inputRef.current?.focus();
    }
  };

  const send = (raw: string) => {
    const text = raw.trim();
    if (!text || working) return;
    add({ kind: "user", text });
    setInput("");
    const previous = pending;
    setPending(null);
    if (previous) {
      run({ query: text, previous }, "Researching…", text, "answered");
    } else {
      run({ query: text }, "Researching…", text, null);
    }
  };

  const pick = (msgId: number, query: string, company: string) => {
    if (working) return;
    setMessages((prev) => prev.map((m) => (m.id === msgId && m.kind === "pick" ? { ...m, chosen: company } : m)));
    add({ kind: "user", text: company });
    run({ query, chosen_company: company }, `Researching ${company}…`, company, "picked");
  };

  const newChat = () => {
    setMessages([]);
    setPending(null);
    setLastRun(null);
    setInput("");
    inputRef.current?.focus();
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    send(input);
  };

  const closeTraces = useCallback(() => setTracesOpen(false), []);

  return (
    <div className="app">
      <header>
        <div className="head-row">
          <h1 className="brand">
            <span className="brand-mark" aria-hidden="true">
              <span style={{ height: 12, background: "var(--bear)" }} />
              <span style={{ height: 18, background: "var(--bull)" }} />
            </span>
            <span>👋 Hi, I&apos;m your Financial Advisor Agent</span>
          </h1>
          <span className="spacer" />
          <button className="btn-ghost" type="button" onClick={newChat} disabled={!!working}>
            New chat
          </button>
        </div>
        <p className="greet">
          Name a company and I&apos;ll research it for you. I look at recent price action, how its sector is doing and its
          financials, then lay out the bull and bear case.
        </p>
      </header>

      <main className="thread" ref={threadRef} aria-live="polite">
        <section className="welcome">
          <p className="label">Try</p>
          <div className="chips">
            {EXAMPLES.map((q) => (
              <button className="chip" type="button" key={q} onClick={() => send(q)} disabled={!!working}>
                {q}
              </button>
            ))}
          </div>
        </section>

        {messages.map((m) => {
          if (m.kind === "user")
            return (
              <div className="msg user" key={m.id}>
                <div className="bubble">{m.text}</div>
              </div>
            );
          if (m.kind === "bot")
            return (
              <div className="msg bot" key={m.id}>
                <div className="bubble">{m.text}</div>
              </div>
            );
          if (m.kind === "pick")
            return <Picker key={m.id} msg={m} disabled={!!working} onPick={(c) => pick(m.id, m.query, c)} />;
          if (m.kind === "answer") return <AnswerCardView key={m.id} answer={m.answer} />;
          return <ReportCard key={m.id} report={m.report} onAnother={() => inputRef.current?.focus()} />;
        })}

        {working && (
          <div className="msg bot">
            <div className="bubble working">
              <span className="dot" aria-hidden="true" />
              {working}
            </div>
          </div>
        )}
      </main>

      <div className="composer">
        {pending && <div className="hint">Answer the question above to continue.</div>}
        <form onSubmit={onSubmit}>
          <input
            ref={inputRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            maxLength={500}
            autoComplete="off"
            placeholder={pending ? "Type your answer…" : "Ask about a company…"}
            aria-label={pending ? "Your answer" : "Ask about a company"}
            disabled={!!working}
          />
          <button className="btn" type="submit" disabled={!!working || !input.trim()}>
            Send
          </button>
        </form>
        <div className="composer-foot">
          <button
            className="btn-ghost"
            type="button"
            onClick={() => setTracesOpen(true)}
            aria-expanded={tracesOpen}
            title="See the graph and every step behind the latest answer"
          >
            <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
              <circle cx="3" cy="3" r="2" fill="none" stroke="currentColor" strokeWidth="1.5" />
              <circle cx="11" cy="7" r="2" fill="none" stroke="currentColor" strokeWidth="1.5" />
              <circle cx="3" cy="11" r="2" fill="none" stroke="currentColor" strokeWidth="1.5" />
              <path d="M5 3.5 9 6M5 10.5 9 8" stroke="currentColor" strokeWidth="1.5" fill="none" />
            </svg>
            Check traces
          </button>
          <div className="footnote">AI-generated research. Not financial advice.</div>
        </div>
      </div>

      {tracesOpen && <TracesDrawer run={lastRun} onClose={closeTraces} />}
    </div>
  );
}
