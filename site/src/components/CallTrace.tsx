import { useEffect, useState } from "react"
import type { TraceChapter, TraceEvent } from "../lib/replays"

type ToolCall = {
  id: string
  name: string
  seq: [number, number]
  ms: number
  ok: boolean
  args: Record<string, unknown>
  result: Record<string, unknown>
  service?: { name: string; endpoint?: string; model?: string; status?: number; ms?: number; requestId?: string; input?: unknown }
}

type Round = {
  number: number
  label: string
  seq: [number, number]
  model: {
    requestId: string
    model: string
    endpoint: string
    ms: number
    status: number
    input: {
      roles: Record<string, number>
      request: string
      tools: string[]
      maxOutput: number
      feedbackIds: string[]
    }
    usage: { input: number | null; output: number | null; cached: number | null }
    finish: string
  }
  calls: ToolCall[]
}

type Archive = { version: 1; rounds: Round[] }
const numberFormat = new Intl.NumberFormat("en-US")
const roles = [["system", "系统"], ["user", "用户"], ["assistant", "助手"], ["tool", "工具结果"]]

function duration(ms: number) {
  return ms >= 1000 ? (ms / 1000).toFixed(1) + " 秒" : ms + " ms"
}

function tokens(value: number | null) {
  return value === null ? "—" : numberFormat.format(value)
}

function Payload({ value }: { value: unknown }) {
  return <pre className="trace-payload"><code>{typeof value === "string" ? value : JSON.stringify(value, null, 2)}</code></pre>
}

function ToolDetails({ call }: { call: ToolCall }) {
  return (
    <details className="call-tool">
      <summary>
        <code>{call.name}</code>
        <span data-error={!call.ok}>{call.ok ? "返回结果" : "工具报错"}</span>
        <span className="trace-muted">#{call.seq[0]}–{call.seq[1]} · {duration(call.ms)}</span>
      </summary>
      <div className="call-tool-body">
        <p className="trace-identifier">调用 ID <code>{call.id}</code></p>
        {Object.keys(call.args).length > 0 && <><h5>参数摘要</h5><Payload value={call.args} /></>}
        {call.service && <><h5>工具内部的服务请求</h5><Payload value={call.service} /></>}
        {Object.keys(call.result).length > 0 && <><h5>结果摘要</h5><Payload value={call.result} /></>}
      </div>
    </details>
  )
}

export function TraceEvents({ events }: { events: TraceEvent[] }) {
  if (events.length === 0) return null
  return (
    <ol className="round-events" aria-label="本轮关键事件">
      {events.map((event) => (
        <li key={event.seq}><code>#{event.seq}</code><span>{event.detail}</span></li>
      ))}
    </ol>
  )
}

function RoundDetails({ round, initial, events }: { round: Round; initial: boolean; events: TraceEvent[] }) {
  const { model, calls } = round
  const failures = calls.filter((call) => !call.ok).length

  return (
    <details className="call-round" open={initial}>
      <summary className="call-round-summary">
        <span className="call-number">第 {round.number} 轮</span>
        <strong>{round.label}</strong>
        <span className="call-round-count" data-error={failures > 0}>
          {calls.length ? calls.length + " 次工具" + (failures ? " · " + failures + " 次报错" : "") : "模型回复"}
        </span>
      </summary>
      <div className="call-round-body">
        <TraceEvents events={events} />
        <div className="call-model">
          <p className="call-model-name"><code>{model.model}</code> <span>HTTP {model.status} · {duration(model.ms)}</span></p>
          <dl className="call-usage">
            <div><dt>输入 tokens</dt><dd>{tokens(model.usage.input)}</dd></div>
            <div><dt>输出 tokens</dt><dd>{tokens(model.usage.output)}</dd></div>
            <div><dt>缓存命中 tokens</dt><dd>{tokens(model.usage.cached)}</dd></div>
          </dl>
          <details className="call-payload">
            <summary>查看模型请求</summary>
            <p className="trace-identifier">请求 ID <code>{model.requestId}</code> · 事件 #{round.seq[0]}–{round.seq[1]}</p>
            <p className="trace-identifier"><code>POST {model.endpoint}</code> · 输出上限 {tokens(model.input.maxOutput)} tokens</p>
            <p className="call-request">{model.input.request}</p>
            <dl className="call-roles">
              {roles.map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{model.input.roles[key] ?? 0}</dd></div>)}
            </dl>
            <p className="trace-identifier">可用工具 <code>{model.input.tools.join(" · ")}</code></p>
            {model.input.feedbackIds.length > 0 && <p className="trace-identifier">末尾的工具结果 <code>{model.input.feedbackIds.join(" · ")}</code></p>}
          </details>
        </div>
        <div className="call-model-result">
          <p className="trace-identifier"><strong>模型响应</strong> <code>{model.finish}</code>
            {calls.length > 0 && <> · 请求 {calls.length} 次工具调用</>}
          </p>
          {calls.length > 0 && (
            <details className="call-payload">
              <summary>查看模型返回的调用摘要</summary>
              <Payload value={calls.map((call) => ({
                id: call.id,
                name: call.name,
                arguments: call.args,
              }))} />
            </details>
          )}
        </div>
        {calls.map((call) => <ToolDetails key={call.id} call={call} />)}
      </div>
    </details>
  )
}

export default function CallTrace({ path, chapters, events }: { path: string; chapters: TraceChapter[]; events: TraceEvent[] }) {
  const [selected, setSelected] = useState(0)
  const [attempt, retry] = useState(0)
  const [rounds, setRounds] = useState<Round[]>()
  const [failed, setFailed] = useState(false)
  const chapter = chapters[selected]

  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const response = await fetch(path, { signal: controller.signal })
        if (!response.ok) throw new Error("Replay request failed")
        const archive: Archive = await response.json()
        if (archive.version !== 1 || !Array.isArray(archive.rounds)) throw new Error("Invalid replay")
        if (!controller.signal.aborted) setRounds(archive.rounds)
      } catch {
        if (!controller.signal.aborted) setFailed(true)
      }
    }
    void load()
    return () => controller.abort()
  }, [path, attempt])

  return (
    <section className="call-trace" id="calls" aria-labelledby="call-trace-title">
      <h4 id="call-trace-title">调用过程</h4>
      {chapters.length > 1 && (
        <div className="lab-options trace-chapters" role="group" aria-label="选择讲解段落">
          {chapters.map((item, index) => (
            <button key={item.start} type="button" aria-pressed={index === selected} onClick={() => setSelected(index)}>{item.title}</button>
          ))}
        </div>
      )}
      <div className="trace-chapter">
        <span className="trace-muted">第 {chapter.start}–{chapter.end} 轮</span>
        <h5>{chapter.title}</h5>
        <p>{chapter.summary}</p>
      </div>
      {rounds ? (
        <ol className="call-rounds" aria-label="模型轮次">
          {rounds.slice(chapter.start - 1, chapter.end).map((round) => {
            const start = round.number === 1 ? 0 : round.seq[0]
            const next = rounds[round.number]?.seq[0] ?? Infinity
            const roundEvents = events.filter((event) => event.seq >= start && event.seq < next)
            return <li key={round.number}><RoundDetails round={round} initial={round.number === chapter.start} events={roundEvents} /></li>
          })}
        </ol>
      ) : failed ? (
        <p role="alert" className="trace-load">调用记录暂时读不到。 <button type="button" onClick={() => { setFailed(false); retry(attempt + 1) }}>重新读取</button></p>
      ) : <p role="status" className="trace-load">正在读取这一阶段的调用记录…</p>}
    </section>
  )
}
