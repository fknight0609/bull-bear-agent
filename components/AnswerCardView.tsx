"use client";

import type { AnswerCard } from "@/lib/api";
import Sources from "./Sources";

export default function AnswerCardView({ answer }: { answer: AnswerCard }) {
  return (
    <article className="report answer">
      <div className="report-head">
        <h2>{answer.company_name}</h2>
        {answer.ticker && <span className="ticker">{answer.ticker}</span>}
      </div>
      <p className="answer-text">{answer.text}</p>
      {answer.facts.length > 0 && (
        <dl className="facts">
          {answer.facts.map((f) => (
            <div className="fact" key={f.label}>
              <dt>{f.label}</dt>
              <dd>{f.value}</dd>
            </div>
          ))}
        </dl>
      )}
      <Sources references={answer.references} />
      <div className="disclaimer">
        <span aria-hidden="true">⚠</span>
        <span>AI-generated and may contain mistakes. Not financial advice.</span>
      </div>
    </article>
  );
}
