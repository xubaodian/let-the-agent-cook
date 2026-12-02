import { useCallback, useEffect, useState } from "react"
import { url } from "../lib/links"
import { rememberSelection, requestedIndex } from "../lib/query-selection"
import type { ReplayStep } from "../lib/replays"
import CallTrace from "./CallTrace"

const interval = 2600

type Props = { steps: ReplayStep[]; provenance?: string; noteUrl?: string }

function elapsed(seconds: number) {
  const minutes = Math.floor(seconds / 60)
  return (minutes ? minutes + " 分 " : "") + seconds % 60 + " 秒"
}

export default function ReplayPlayer({ steps, provenance, noteUrl }: Props) {
  const [index, setIndex] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [source, setSource] = useState<File>()
  const last = steps.length - 1
  const step = steps[index]
  const trace = step.trace
  const principle = step.principle
  const principleUrl = principle?.note ? url("notes/" + principle.note + "/") : noteUrl

  const showStep = useCallback((next: number) => {
    setIndex(next)
    rememberSelection("step", steps[next].id)
  }, [steps])

  useEffect(() => {
    setIndex(requestedIndex(steps, "step"))
  }, [steps])

  useEffect(() => {
    if (!playing || index === last) return
    const timer = window.setTimeout(() => {
      if (index + 1 === last) setPlaying(false)
      showStep(index + 1)
    }, interval)
    return () => window.clearTimeout(timer)
  }, [playing, index, last, showStep])

  function select(next: number) {
    setPlaying(false)
    showStep(next)
  }

  function toggle() {
    if (last === 0) return
    if (!playing && index === last) showStep(0)
    setPlaying(!playing)
  }

  return (
    <section id="replay" className="case-section" aria-labelledby="replay-title">
      <div className="section-heading">
        <h2 id="replay-title">{provenance ? "会话回放" : "执行回放"}</h2>
        <span className="step-count" aria-label="回放进度">{index + 1} / {steps.length}</span>
      </div>
      {provenance && <p className="replay-source">{provenance}</p>}
      <div className={provenance ? "replay session-replay" : "replay"}>
        <ol className="step-list" aria-label="回放步骤">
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
        <div className="replay-main">
          <div id="replay-step" data-event-seq={step.seq} className="step-detail" aria-live={playing ? "off" : "polite"}>
            <h3>{step.title}</h3>
            {step.request && <blockquote className="step-request">{step.request}</blockquote>}
            <p>{step.detail}</p>
            {!!step.events?.length && (
              <ul className="step-events" aria-label={provenance ? "可见的工具调用" : "关联事件"}>
                {step.events.map((event) => <li key={event}><code>{event}</code></li>)}
              </ul>
            )}
            {step.trace && (
              <dl className="stage-facts">
                <div><dt>用时</dt><dd>{elapsed(step.trace.seconds)}</dd></div>
                <div><dt>模型调用</dt><dd>{step.trace.modelCalls}</dd></div>
                <div><dt>工具调用</dt><dd>{step.trace.toolCalls}</dd></div>
                <div><dt>工具报错</dt><dd>{step.trace.toolErrors}</dd></div>
                {step.trace.peakInputTokens !== undefined &&
                  <div><dt>峰值输入 tokens</dt><dd>{step.trace.peakInputTokens.toLocaleString("en-US")}</dd></div>}
              </dl>
            )}
            <div className="step-links">
              {trace?.callsPath && <a className="text-link" href="#calls">看调用过程 <span aria-hidden="true">↓</span></a>}
              {principle && principleUrl && (
                <a className="text-link" href={principleUrl + "#" + principle.anchor}>{principle.label} <span aria-hidden="true">↗</span></a>
              )}
              {step.output && <a className="text-link" href={"?step=" + step.id + "&output=" + step.output + "#outputs"}>看这一步的产物 <span aria-hidden="true">↓</span></a>}
            </div>
          </div>
          <progress className="replay-progress" value={index + 1} max={steps.length} aria-label="回放进度" />
          <div className="playback" role="group" aria-label="播放控制">
            <button type="button" onClick={() => select(index - 1)} disabled={index === 0}>上一步</button>
            <button type="button" className="play" onClick={toggle} disabled={last === 0}>{playing ? "暂停" : "播放"}</button>
            <button type="button" onClick={() => select(index + 1)} disabled={index === last}>下一步</button>
            <button type="button" onClick={() => select(0)} disabled={index === 0 && !playing}>回到开头</button>
          </div>
          {step.trace && (
            <details className="trace-events" key={step.id}>
              <summary>查看关键事件</summary>
              <ol>
                {step.trace.events.map(({ seq, name, detail }) => (
                  <li key={seq}><span className="trace-seq">#{seq}</span><div><code>{name}</code><p>{detail}</p></div></li>
                ))}
              </ol>
            </details>
          )}
        </div>
      </div>
      {trace?.callsPath && !!trace.chapters?.length &&
        <CallTrace key={step.id} path={url(trace.callsPath)} chapters={trace.chapters} source={source} setSource={setSource} />}
    </section>
  )
}
