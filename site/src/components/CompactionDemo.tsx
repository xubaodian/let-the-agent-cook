import { useId, useState } from "react"

const inputLimit = 360_000
const axis = 420_000
const base = 18_000
const recent = 12_000
const summary = 1_200
const sizes = [342_000, 360_000, 384_000]
const format = new Intl.NumberFormat("en-US")

const checkpoint = [
  ["任务与当前状态", "交付一份 6 页活动报告。桌面版通过检查，移动端复验仍待完成。"],
  ["已完成工作", "清洗了签到数据，生成网页和 PDF，修复了报名按钮错位。"],
  ["当前产物或者文件", "data/counts.json · out/index.html · out/report.pdf"],
  ["工具与验证状态", "桌面截图覆盖按钮改动前的版本。改完后只跑过静态检查。"],
  ["任务进度", "已读取报告模板和移动端验收要求。下一步打开 out/index.html 检查窄屏。"],
  ["未完成与不确定事项", "确认按钮和文字没有溢出。验证通过后重新提交最终文件。"],
]

type Segment = { label: string; tokens: number; kind: "base" | "history" | "summary" | "recent" }

function BudgetBar({ caption, segments }: { caption: string; segments: Segment[] }) {
  const total = segments.reduce((used, segment) => used + segment.tokens, 0)
  return (
    <div className="budget-row">
      <div className="budget-caption"><strong>{caption}</strong><span>{format.format(total)} tokens</span></div>
      <div className="budget-track" role="img" aria-label={segments.map(({ label, tokens }) => label + " " + format.format(tokens)).join("，")}>
        {segments.map(({ tokens, kind }) => <span key={kind} className={"budget-" + kind} style={{ width: (tokens / axis) * 100 + "%" }} />)}
        <span className="budget-limit" style={{ left: (inputLimit / axis) * 100 + "%" }} />
      </div>
      <ul className="budget-key">
        {segments.map(({ kind, label, tokens }) => <li key={kind}><span className={"budget-" + kind} aria-hidden="true" />{label} {format.format(tokens)}</li>)}
      </ul>
    </div>
  )
}

export default function CompactionDemo() {
  const heading = useId()
  const [size, setSize] = useState(sizes[2])
  const [applied, setApplied] = useState(false)
  const over = size > inputLimit
  const status = over ? "超过预算，准备压缩" : "在预算内，直接请求模型"
  const baseSegment = { label: "指令与原始任务", tokens: base, kind: "base" } as const
  const recentSegment = { label: "近期完整工具轮次", tokens: recent, kind: "recent" } as const
  const before: Segment[] = [baseSegment, { label: "较早历史", tokens: size - base - recent, kind: "history" }, recentSegment]
  const after: Segment[] = [baseSegment, { label: "检查点", tokens: summary, kind: "summary" }, recentSegment]

  return (
    <section className="learning-lab" aria-labelledby={heading}>
      <header className="lab-header">
        <h3 id={heading}>把较早的工具历史换成检查点</h3>
        <p>活动报告任务的示例预算。改变下一次请求的输入长度，看哪些信息会带进模型。</p>
        <div className="lab-options" role="group" aria-label="选择示例输入量">
          {sizes.map((tokens) => (
            <button key={tokens} type="button" aria-pressed={tokens === size} onClick={() => {
              setSize(tokens)
              setApplied(false)
            }}>{format.format(tokens)} tokens</button>
          ))}
        </div>
      </header>
      <div className="lab-body">
        <p className="budget-status" role="status">
          输入预算 {format.format(inputLimit)} tokens · {applied ? "检查点已生成，可以继续请求模型" : status}
        </p>
        <BudgetBar caption={applied ? "压缩前的模型输入" : "准备发出的请求"} segments={before} />
        {applied && (
          <>
            <BudgetBar caption="压缩后的模型输入" segments={after} />
            <dl className="checkpoint-example" aria-label="示例检查点">
              {checkpoint.map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}
            </dl>
          </>
        )}
      </div>
      <footer className="lab-footer">
        <small>示例数字 · 每次模型调用的输出上限另计，为 50,000 tokens。</small>
        <button className="lab-primary" type="button" disabled={!over || applied} onClick={() => setApplied(true)}>
          {applied ? "已生成示例检查点" : "模拟压缩"}
        </button>
      </footer>
    </section>
  )
}
