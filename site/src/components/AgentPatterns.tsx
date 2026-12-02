import { useId, useState } from "react"

type Node = { title: string; role: string; value: string; tone?: "model" | "result" }
type Scenario = { label: string; nodes: Node[]; returnAt?: number }
type Lesson = { title: string; prompt: string; scenarios: Scenario[] }

const lessons = {
  "model-call": {
    title: "给同一个问题换一条系统提示词",
    prompt: "用户问题：水烧开后，为什么水壶嘴会冒白气？",
    scenarios: [
      {
        label: "讲给小朋友",
        nodes: [
          { title: "组装消息", role: "应用", value: "system：给 8 岁小朋友解释，用两句话。\nuser：水烧开后，为什么水壶嘴会冒白气？" },
          { title: "生成一次回答", role: "模型", tone: "model", value: "模型根据这两条消息逐步生成文本。应用只发出一次请求。" },
          { title: "文本返回", role: "应用收到", tone: "result", value: "水烧开后，热的水蒸气遇到冷空气，会变成许多很小的水滴。你看到的一团白气，就是这些小水滴。" },
        ],
      },
      {
        label: "写进实验记录",
        nodes: [
          { title: "组装消息", role: "应用", value: "system：用实验记录的口吻，区分现象与原因。\nuser：水烧开后，为什么水壶嘴会冒白气？" },
          { title: "生成一次回答", role: "模型", tone: "model", value: "用户问题保持相同。系统提示词改变了输出的结构与用语。" },
          { title: "文本返回", role: "应用收到", tone: "result", value: "现象：壶口外出现白雾。\n解释：水蒸气在较冷空气中凝结成小液滴，液滴散射光线，形成可见白雾。" },
        ],
      },
    ],
  },
  workflow: {
    title: "给报销审批加一个 AI 节点",
    prompt: "财务流程已有固定规则。提交凭证后读取金额，再按字段是否齐全决定去哪里。",
    scenarios: [
      {
        label: "传统录入",
        nodes: [
          { title: "提交凭证", role: "表单", value: "员工提交车票，并手动填入金额 86 元。" },
          { title: "读取表单字段", role: "程序", value: '{ "amountCny": 86, "category": "交通" }' },
          { title: "校验金额", role: "规则", value: "金额是正数，凭证已上传。程序把记录送到主管审批。" },
          { title: "送主管审批", role: "系统", tone: "result", value: "报销金额 86 元。等待主管批准。" },
        ],
      },
      {
        label: "AI 读清晰票据",
        nodes: [
          { title: "提交凭证", role: "表单", value: "员工只上传车票照片，票面清楚写着 86 元。" },
          { title: "提取金额和类别", role: "模型", tone: "model", value: '{ "amountCny": 86, "category": "交通" }' },
          { title: "校验金额", role: "规则", value: "模型结果经过同一条字段校验，金额是正数，程序选择审批分支。" },
          { title: "送主管审批", role: "系统", tone: "result", value: "报销金额 86 元。等待主管批准。" },
        ],
      },
      {
        label: "AI 读裁切票据",
        nodes: [
          { title: "提交凭证", role: "表单", value: "照片裁掉了票面右下角，金额不可见。" },
          { title: "提取金额和类别", role: "模型", tone: "model", value: '{ "amountCny": null, "category": "交通" }' },
          { title: "校验金额", role: "规则", value: "金额缺失。程序根据预先写好的分支转给录入员。" },
          { title: "转人工补录", role: "系统", tone: "result", value: "待补字段：报销金额。等待上传一张完整凭证。" },
        ],
      },
    ],
  },
  "plan-execute": {
    title: "把展览推荐拆成可验收的任务",
    prompt: "为周末亲子活动选三个展馆，要求跨馆路线可行。计划要说明从哪儿拿到证据。",
    scenarios: [
      {
        label: "来源齐全",
        nodes: [
          { title: "生成计划", role: "规划器", tone: "model", value: "① 核对各馆开放时段\n② 对开放的场馆计算路程，需要 ①\n③ 按开放时间排列三个可行站点，需要 ②" },
          { title: "执行开放时段检查", role: "执行器", value: "主馆 9:00–17:00，科学馆 10:00–16:00，天文馆 10:00–18:00。三份馆方公告齐备。" },
          { title: "执行路线检查", role: "执行器", value: "核对跨馆交通时间，确认两次换馆均可在关门前完成。" },
          { title: "提交活动路线", role: "验收", tone: "result", value: "主馆 → 科学馆 → 天文馆。每站附开放时段与出处。" },
        ],
      },
      {
        label: "原定场馆闭馆",
        nodes: [
          { title: "生成计划", role: "规划器", tone: "model", value: "① 核对各馆开放时段\n② 对开放的场馆计算路程，需要 ①\n③ 按开放时间排列三个可行站点，需要 ②" },
          { title: "执行开放时段检查", role: "执行器", value: "主馆和科学馆开放。天文馆公告显示本周末临时闭馆。" },
          { title: "重排未完成步骤", role: "规划器", tone: "model", value: "保留已核实的两馆时段。新增「查自然馆候补」，调整路线检查的输入。" },
          { title: "提交更新的路线", role: "验收", tone: "result", value: "执行器核实候补公告和车程，提交主馆 → 科学馆 → 自然馆。" },
        ],
      },
    ],
  },
  "agent-loop": {
    title: "让昨天的报表重新跑起来",
    prompt: "用户只描述了现象。模型先请求运行报表，工具的结果决定下一轮去哪找原因。",
    scenarios: [
      {
        label: "运行时缺少输入",
        returnAt: 2,
        nodes: [
          { title: "请求运行报表", role: "模型", tone: "model", value: 'run_report({ "file": "daily.csv" })' },
          { title: "返回执行结果", role: "工具反馈", value: '{ "error": "FILE_NOT_FOUND", "path": "daily.csv" }' },
          { title: "选择下一次行动", role: "模型", tone: "model", value: "调用 list_files，发现文件在 incoming/daily.csv。用新路径重新运行报表。" },
          { title: "结果通过检查", role: "结束条件", tone: "result", value: "第二次运行成功。对比输入与报表的行数，文件可以交付。" },
        ],
      },
      {
        label: "运行时列名变更",
        returnAt: 2,
        nodes: [
          { title: "请求运行报表", role: "模型", tone: "model", value: 'run_report({ "file": "daily.csv" })' },
          { title: "返回执行结果", role: "工具反馈", value: '{ "error": "COLUMN_MISSING", "column": "spent_usd" }' },
          { title: "选择下一次行动", role: "模型", tone: "model", value: "调用 read_header，看到新列 amount_usd。读取导出说明核对单位，再调整字段映射并重跑。" },
          { title: "结果通过检查", role: "结束条件", tone: "result", value: "第二次运行成功。核验映射和合计，文件可以交付。" },
        ],
      },
    ],
  },
} satisfies Record<string, Lesson>

export type Pattern = keyof typeof lessons

export default function AgentPatterns({ pattern }: { pattern: Pattern }) {
  const heading = useId()
  const [scenarioIndex, setScenario] = useState(0)
  const [index, setIndex] = useState(0)
  const lesson: Lesson = lessons[pattern]
  const scenario = lesson.scenarios[scenarioIndex]
  const node = scenario.nodes[index]
  const last = scenario.nodes.length - 1

  return (
    <section className="learning-lab" aria-labelledby={heading}>
      <header className="lab-header">
        <h3 id={heading}>{lesson.title}</h3>
        <p>{lesson.prompt}</p>
        <div className="lab-options" role="group" aria-label="选择示例条件">
          {lesson.scenarios.map(({ label }, i) => (
            <button key={label} type="button" aria-pressed={scenarioIndex === i} onClick={() => { setScenario(i); setIndex(0) }}>
              {label}
            </button>
          ))}
        </div>
      </header>
      <div className="lab-body">
        <ol className="lab-flow" aria-label="执行路径">
          {scenario.nodes.map(({ title, role, tone }, i) => (
            <li key={i}>
              <button type="button" data-tone={tone} aria-current={i === index ? "step" : undefined} onClick={() => setIndex(i)}>
                <span>{role}</span><strong>{title}</strong>
              </button>
            </li>
          ))}
        </ol>
        {scenario.returnAt !== undefined && (
          <div className="lab-return" data-active={index === scenario.returnAt}>
            <span aria-hidden="true">↺</span> 工具反馈回到模型，继续下一轮
          </div>
        )}
        <div className="lab-payload" aria-live="polite">
          <h4>{node.title}</h4>
          <p>{node.value}</p>
        </div>
      </div>
      <footer className="lab-footer">
        <small>示意流程 · {index + 1} / {last + 1}</small>
        <div className="lab-options">
          <button type="button" disabled={index === 0} onClick={() => setIndex(index - 1)}>上一步</button>
          <button type="button" className="lab-primary" disabled={index === last} onClick={() => setIndex(index + 1)}>下一步</button>
        </div>
      </footer>
    </section>
  )
}
