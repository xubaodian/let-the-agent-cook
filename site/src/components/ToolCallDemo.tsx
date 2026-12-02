import { useId, useState } from "react"

const schema = {
  type: "function",
  name: "read_release_status",
  description: "读取工作区里的发布检查报告。",
  parameters: {
    type: "object",
    properties: { path: { type: "string" } },
    required: ["path"],
    additionalProperties: false,
  },
}

const scenarios = [
  { label: "报告存在", path: "release.json" },
  { label: "报告没生成", path: "latest.json" },
  { label: "参数类型错误", path: 42 },
]

const stages = [
  { role: "请求", title: "注册工具" },
  { role: "模型", title: "发出调用", tone: "model" },
  { role: "运行时", title: "校验并分发" },
  { role: "回写", title: "收到 Observation", tone: "result" },
]

type Result = {
  output: { ok: boolean; checks?: { build: string; smoke: string }; code?: string; message?: string }
  execution: string
  next: string
}

async function invoke(name: string, args: { path: string | number }): Promise<Result> {
  if (name !== schema.name || typeof args.path !== "string") {
    return {
      output: { ok: false, code: "INVALID_ARGUMENT", message: "path 应为字符串。" },
      execution: "参数校验失败，文件处理函数没有运行。",
      next: "用字符串路径重发调用，再检查返回值。",
    }
  }

  const report = new File([JSON.stringify({ build: "passed", smoke: "pending" })], "release.json")
  if (args.path !== report.name) {
    return {
      output: { ok: false, code: "NOT_FOUND", message: "样例工作区没有 " + args.path },
      execution: "分发器调用了文件处理函数。工作区里没有这个文件。",
      next: "先用列目录工具确认报告路径，再决定是否生成报告。",
    }
  }
  const checks = JSON.parse(await report.text())
  return {
    output: { ok: true, checks },
    execution: "文件处理函数读取了浏览器里的样例文件 release.json。",
    next: "构建已通过。冒烟测试处于 pending，先完成测试再决定能否发布。",
  }
}

export default function ToolCallDemo() {
  const heading = useId()
  const [scenario, setScenario] = useState(0)
  const [stage, setStage] = useState(0)
  const [result, setResult] = useState<Result>()
  const [busy, setBusy] = useState(false)
  const args = { path: scenarios[scenario].path }
  const callId = "call_release_01"
  const call = { type: "function_call", name: schema.name, call_id: callId, arguments: JSON.stringify(args) }
  const response = result && { type: "function_call_output", call_id: callId, output: JSON.stringify(result.output) }
  const code = [schema, call, args, response][stage]

  async function run() {
    setBusy(true)
    try {
      setResult(await invoke(call.name, args))
      setStage(3)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="learning-lab" aria-labelledby={heading}>
      <header className="lab-header">
        <h3 id={heading}>跟踪一次发布检查</h3>
        <p>用户问「可以发布吗？」试着改变模型给出的路径，看看调用 ID 如何把结果接回来。</p>
        <div className="lab-options" role="group" aria-label="选择工具参数">
          {scenarios.map(({ label }, i) => (
            <button key={label} type="button" aria-pressed={i === scenario} disabled={busy} onClick={() => {
              setScenario(i)
              setStage(1)
              setResult(undefined)
            }}>{label}</button>
          ))}
        </div>
      </header>
      <div className="lab-body">
        <ol className="lab-flow" aria-label="工具调用链">
          {stages.map(({ role, title, tone }, i) => (
            <li key={role}>
              <button type="button" data-tone={tone} aria-current={stage === i ? "step" : undefined} onClick={() => setStage(i)}>
                <span>{role}</span><strong>{title}</strong>
              </button>
            </li>
          ))}
        </ol>
        <div className="lab-payload" aria-live="polite">
          <h4>{stages[stage].title}</h4>
          {stage === 2 && <p>先检查工具是否允许，再解析和校验参数。通过后才执行注册的文件处理函数。</p>}
          {code ? <pre><code>{JSON.stringify(code, null, 2)}</code></pre> : <p>执行后会在这里显示带同一个 <code>call_id</code> 的结果。</p>}
          {stage === 3 && result && (
            <>
              <p>{result.execution}</p>
              <p><strong>下一步示意</strong>　{result.next}</p>
            </>
          )}
        </div>
      </div>
      <footer className="lab-footer">
        <small>模型消息为示意，样例文件读取在浏览器里执行。</small>
        <button type="button" className="lab-primary" disabled={busy} onClick={() => void run()}>
          {busy ? "执行中…" : "执行工具调用"}
        </button>
      </footer>
    </section>
  )
}
