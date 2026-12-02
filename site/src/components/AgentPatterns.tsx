import { useId, useState } from "react"

type PlanTask = { id: string; title: string; after?: string; update?: "已完成" | "新增" }
type Node = { title: string; role: string; value: string; tone?: "model" | "result"; tasks?: PlanTask[] }
type Scenario = { label: string; nodes: Node[]; returnAt?: number; branch?: string }
type Branch = { id: string; condition: string; title: string }
type Lesson = { title: string; prompt: string; scenarios: Scenario[]; branches?: Branch[] }

const localizationStart = {
  title: "提取商品事实",
  role: "AI 节点",
  tone: "model",
  value: "原文写着可折叠台灯，附 1.5 米电源线。模型提取品类和数值，连同术语表交给下一步。",
} as const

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
    title: "把商品说明本地化",
    prompt: "同一套流程给商品页生成印尼语版本。每份文案都经过事实提取、翻译和审校，程序按审校结果分流。",
    branches: [
      { id: "draft", condition: "审校通过", title: "保存译文草稿" },
      { id: "review", condition: "发现差异", title: "交给人工校对" },
    ],
    scenarios: [
      {
        label: "译文保留了数值",
        branch: "draft",
        nodes: [
          localizationStart,
          { title: "翻译商品说明", role: "AI 节点", tone: "model", value: "Lampu meja lipat dengan kabel 1,5 m.\n译文是「带 1.5 米电源线的可折叠台灯」。" },
          { title: "审校译文", role: "AI 节点", tone: "model", value: "审校将译文与原文事实逐项对照。印尼语里的 1,5 m 和原文的 1.5 m 数值相同，返回审核通过。" },
          { title: "保存译文草稿", role: "程序", tone: "result", value: "程序识别到审核通过，按既定规则保存到草稿。译文留待后续发布。" },
        ],
      },
      {
        label: "译文误改了数值",
        branch: "review",
        nodes: [
          localizationStart,
          { title: "翻译商品说明", role: "AI 节点", tone: "model", value: "Lampu meja lipat dengan kabel 15 m.\n这份译文漏掉了小数分隔符，把 1.5 米写成了 15 米。" },
          { title: "审校译文", role: "AI 节点", tone: "model", value: "审校发现线长从 1.5 米变成了 15 米，返回需要人工校对，并指出差异出在哪个字段。" },
          { title: "交给人工校对", role: "程序", tone: "result", value: "程序按既定规则安排人工校对。校对员同时收到英文原文、印尼文译稿和线长差异。" },
        ],
      },
    ],
  },
  "plan-execute": {
    title: "为文档站做一次站内搜索",
    prompt: "切换目标，比较规划器生成的任务和依赖。执行中发现新情况时，可以调整还没做的部分。",
    scenarios: [
      {
        label: "按标题找文档",
        nodes: [
          { title: "给出目标", role: "用户", value: "「输入文档标题的一部分，就能找到对应页面。」" },
          {
            title: "拆出计划", role: "规划器", tone: "model", value: "标题和链接足以完成这项需求。规划器给出三项可执行的任务。",
            tasks: [
              { id: "A", title: "列出已发布文档的标题和链接" },
              { id: "B", title: "构建轻量索引，接入标题搜索框", after: "A" },
              { id: "C", title: "检查部分匹配和无结果提示", after: "B" },
            ],
          },
          { title: "执行计划", role: "执行器", value: "把标题、链接写入索引，在页面接上搜索框。用户输入关键词时，只匹配标题。" },
          { title: "验收搜索", role: "验收", tone: "result", value: "输入「安装」能找到「快速安装」。不存在的词显示无结果提示。" },
        ],
      },
      {
        label: "按正文找段落",
        nodes: [
          { title: "给出目标", role: "用户", value: "「关键词在正文里也要搜得到。点结果后，要跳到命中的段落。」" },
          {
            title: "拆出计划", role: "规划器", tone: "model", value: "规划器需要按段落收录文字和跳转目标，这次生成了四项任务。",
            tasks: [
              { id: "A", title: "盘点已发布的文档和正文结构" },
              { id: "B", title: "提取段落文字和现有锚点，生成索引", after: "A" },
              { id: "C", title: "展示匹配片段，接好段落跳转", after: "B" },
              { id: "D", title: "用只出现在正文里的词验收", after: "C" },
            ],
          },
          { title: "发现缺少锚点", role: "执行器", value: "任务 A 已完成。检查时发现部分页面的段落没有可跳转的锚点，B 无法直接生成完整索引。" },
          {
            title: "更新剩余计划", role: "规划器", tone: "model", value: "保留已完成的盘点结果。先在构建时补齐锚点，再执行原来的索引、界面和验收任务。",
            tasks: [
              { id: "A", title: "盘点已发布文档和正文结构", update: "已完成" },
              { id: "A1", title: "为缺少目标的段落生成稳定锚点", after: "A", update: "新增" },
              { id: "B", title: "用更新后的段落和锚点构建索引", after: "A1" },
              { id: "C", title: "接入片段显示和跳转", after: "B" },
              { id: "D", title: "核对正文命中和段落位置", after: "C" },
            ],
          },
          { title: "验收跳转", role: "验收", tone: "result", value: "输入仅出现在正文里的「离线模式」，搜索结果显示相关片段。打开结果，页面定位到命中的段落。" },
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
  const flow = lesson.branches ? scenario.nodes.slice(0, last) : scenario.nodes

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
          {flow.map(({ title, role, tone }, i) => (
            <li key={i}>
              <button type="button" data-tone={tone} aria-current={i === index ? "step" : undefined} onClick={() => setIndex(i)}>
                <span>{role}</span><strong>{title}</strong>
              </button>
            </li>
          ))}
        </ol>
        {lesson.branches && (
          <div className="lab-branches" role="group" aria-label="固定的审校分支">
            {lesson.branches.map((branch) => (
              <button
                key={branch.id}
                type="button"
                data-route={branch.id === scenario.branch}
                aria-current={branch.id === scenario.branch && index === last ? "step" : undefined}
                disabled={branch.id !== scenario.branch}
                onClick={() => setIndex(last)}
              >
                <span>{branch.condition}</span><strong>{branch.title}</strong>
              </button>
            ))}
          </div>
        )}
        {scenario.returnAt !== undefined && (
          <div className="lab-return" data-active={index === scenario.returnAt}>
            <span aria-hidden="true">↺</span> 工具反馈回到模型，继续下一轮
          </div>
        )}
        <div className="lab-payload" aria-live="polite">
          <h4>{node.title}</h4>
          <p>{node.value}</p>
          {node.tasks && (
            <ol className="lab-plan-list" aria-label="规划器生成的任务">
              {node.tasks.map((task) => (
                <li key={task.id}>
                  <code>{task.id}</code>
                  <span>{task.title}{task.after && <small>依赖 {task.after}</small>}</span>
                  {task.update && <small>{task.update}</small>}
                </li>
              ))}
            </ol>
          )}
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
