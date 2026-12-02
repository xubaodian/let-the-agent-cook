import { useEffect, useState } from "react"
import { url } from "../lib/links"
import { rememberSelection, requestedIndex } from "../lib/query-selection"
import type { ReplayStep } from "../lib/replays"
import CallTrace, { TraceEvents } from "./CallTrace"

type Props = { steps: ReplayStep[]; provenance?: string; noteUrl?: string }

function elapsed(seconds: number) {
  const minutes = Math.floor(seconds / 60)
  return (minutes ? minutes + " 分 " : "") + seconds % 60 + " 秒"
}

export default function SessionReplay({ steps, provenance, noteUrl }: Props) {
  const [index, setIndex] = useState(0)
  const step = steps[index]
  const trace = step.trace
  const principle = step.principle
  const principleUrl = principle?.note ? url("notes/" + principle.note + "/") : noteUrl

  useEffect(() => {
    setIndex(requestedIndex(steps, "step"))
  }, [steps])

  function select(next: number) {
    setIndex(next)
    rememberSelection("step", steps[next].id)
  }

  return (
    <section id="replay" className="case-section" aria-labelledby="replay-title">
      <div className="section-heading"><h2 id="replay-title">会话回放</h2></div>
      {provenance && <p className="replay-source">{provenance}</p>}
      <div className="replay">
        <ol className="step-list" aria-label="回放阶段">
          {steps.map((item, i) => (
            <li key={item.id}>
              <button
                type="button"
                aria-current={i === index ? "step" : undefined}
                aria-controls="replay-step"
                onClick={() => select(i)}
              >
                <span className="step-number" aria-hidden="true">{i + 1}</span>
                <span>{item.title}</span>
              </button>
            </li>
          ))}
        </ol>
        <div className="replay-main" id="replay-step" data-event-seq={step.seq}>
          <div className="step-detail" aria-live="polite">
            <h3>{step.title}</h3>
            {step.request && <blockquote className="step-request">{step.request}</blockquote>}
            <p>{step.detail}</p>
            {!!step.events?.length && (
              <ul className="step-events" aria-label="使用的工具">
                {step.events.map((event) => <li key={event}><code>{event}</code></li>)}
              </ul>
            )}
            {trace && (
              <dl className="stage-facts">
                <div><dt>用时</dt><dd>{elapsed(trace.seconds)}</dd></div>
                <div><dt>模型调用</dt><dd>{trace.modelCalls}</dd></div>
                <div><dt>工具调用</dt><dd>{trace.toolCalls}</dd></div>
                <div><dt>工具报错</dt><dd>{trace.toolErrors}</dd></div>
                {trace.peakInputTokens !== undefined &&
                  <div><dt>峰值输入 tokens</dt><dd>{trace.peakInputTokens.toLocaleString("en-US")}</dd></div>}
              </dl>
            )}
            <div className="step-links">
              {principle && principleUrl && (
                <a className="text-link" href={principleUrl + "#" + principle.anchor}>{principle.label} <span aria-hidden="true">↗</span></a>
              )}
              {step.output && <a className="text-link" href={"?step=" + step.id + "&output=" + step.output + "#outputs"}>看这一步的产物 <span aria-hidden="true">↓</span></a>}
            </div>
          </div>
          {trace && (
            trace.callsPath && trace.chapters?.length ? (
              <CallTrace key={step.id} path={url(trace.callsPath)} chapters={trace.chapters} events={trace.events} />
            ) : <TraceEvents events={trace.events} />
          )}
        </div>
      </div>
    </section>
  )
}
