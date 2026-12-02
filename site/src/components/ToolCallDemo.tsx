import { useId, useState } from "react"

const title = "三体"
const schema = {
  type: "function",
  name: "lookup_book",
  description: "按书名查询中心馆的可借副本数。",
  parameters: {
    type: "object",
    properties: { title: { type: "string" } },
    required: ["title"],
    additionalProperties: false,
  },
}

const catalogs = [
  { label: "有书可借", books: [{ title, available: 2 }] },
  { label: "已全部借出", books: [{ title, available: 0 }] },
  { label: "馆藏未收录", books: [{ title: "小王子", available: 1 }] },
]

const stages = [
  { role: "应用", title: "提供查询工具" },
  { role: "模型", title: "请求查书", tone: "model" },
  { role: "应用", title: "查询样例馆藏" },
  { role: "模型", title: "回答读者", tone: "result" },
]

function lookupBook(books: { title: string; available: number }[], query: string) {
  const book = books.find((item) => item.title === query)
  return { title: query, branch: "中心馆", found: !!book, available: book?.available ?? null }
}

type LookupResult = ReturnType<typeof lookupBook>

function answer(result: LookupResult) {
  if (!result.found) return "中心馆的馆藏里没有找到《三体》。"
  if (result.available === 0) return "中心馆有《三体》，但目前都借出去了。"
  return "《三体》在中心馆还有 " + result.available + " 本可以借。"
}

export default function ToolCallDemo() {
  const heading = useId()
  const [scenario, setScenario] = useState(0)
  const [stage, setStage] = useState(0)
  const [result, setResult] = useState<LookupResult>()
  const callId = "call_book_0" + (scenario + 1)
  const args = { title }
  const call = { type: "function_call", name: schema.name, call_id: callId, arguments: JSON.stringify(args) }
  const reply = result && { type: "function_call_output", call_id: callId, output: JSON.stringify(result) }

  const details = [
    { text: "应用告诉模型，它有一个查询馆藏的工具，输入一本书的书名，就能查到可借数量。", code: schema },
    { text: "模型从问题里提取出书名「三体」，返回一条查询请求。", code: call },
    { text: result ? "应用按书名查了样例馆藏，再把查询结果交回给模型。" : "应用收到书名后，运行实际的馆藏查询。点下方按钮，可以看到返回结果。", code: result },
    { text: result ? answer(result) : "模型拿到查询结果后，再给读者一个回答。", code: reply },
  ]
  const current = details[stage]

  function run() {
    setResult(lookupBook(catalogs[scenario].books, args.title))
    setStage(stages.length - 1)
  }

  return (
    <section className="learning-lab" aria-labelledby={heading}>
      <header className="lab-header">
        <h3 id={heading}>查一次图书库存</h3>
        <p>读者问「《三体》现在能借到吗？」试试查询不同的样例馆藏。</p>
        <div className="lab-options" role="group" aria-label="切换样例馆藏">
          {catalogs.map(({ label }, i) => (
            <button key={label} type="button" aria-pressed={i === scenario} onClick={() => {
              setScenario(i)
              setStage(0)
              setResult(undefined)
            }}>{label}</button>
          ))}
        </div>
      </header>
      <div className="lab-body">
        <ol className="lab-flow" aria-label="工具调用链">
          {stages.map(({ role, title: name, tone }, i) => (
            <li key={name}>
              <button type="button" data-tone={tone} aria-current={stage === i ? "step" : undefined} onClick={() => setStage(i)}>
                <span>{role}</span><strong>{name}</strong>
              </button>
            </li>
          ))}
        </ol>
        <div className="lab-payload" aria-live="polite">
          <h4>{stages[stage].title}</h4>
          <p>{current.text}</p>
          {current.code && (
            <details key={scenario + "-" + stage} className="tool-demo-json">
              <summary>查看 JSON</summary>
              <pre><code>{JSON.stringify(current.code, null, 2)}</code></pre>
            </details>
          )}
        </div>
      </div>
      <footer className="lab-footer">
        <small>样例馆藏在浏览器里查询，模型消息使用预设示意。</small>
        <button type="button" className="lab-primary" onClick={run}>查询馆藏</button>
      </footer>
    </section>
  )
}
