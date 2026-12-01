import { useState } from "react"

const patterns = [
  {
    id: "model-call",
    label: "单次调用",
    decision: "程序发出一次请求",
    steps: [
      ["输入", "把一段示例退货条款和改写要求交给模型。"],
      ["输出", "模型生成一段顾客看得懂的说明。"],
    ],
  },
  {
    id: "chatbot",
    label: "Chatbot",
    decision: "用户决定何时追问",
    steps: [
      ["历史", "会话里已经解释过示例退货条款。"],
      ["追问", "顾客接着问「那已拆封的商品呢？」"],
      ["再调用", "应用提供此前的对话，模型结合条款回答。"],
    ],
  },
  {
    id: "workflow",
    label: "Workflow",
    decision: "程序预先安排步骤",
    steps: [
      ["读数据", "按订单号取得下单时间和商品类别。"],
      ["查规则", "程序按商品类别取相应条款。"],
      ["出结果", "字段齐全就组装说明。缺字段时转人工，这是预设分支。"],
    ],
  },
  {
    id: "plan-execute",
    label: "Plan-and-Execute",
    decision: "规划器定步骤，执行器推进",
    steps: [
      ["计划", "比较三个渠道的售后规则，先找各自条款，再抽取条件，最后汇总。"],
      ["执行", "执行器逐项取得资料和条件。"],
      ["调整", "缺少某个渠道的资料时，规划器可以加入补查步骤。"],
    ],
  },
  {
    id: "agent-loop",
    label: "Agent Loop",
    decision: "模型根据结果选择下一步",
    steps: [
      ["行动", "模型请求查询订单。运行时校验参数，执行工具。"],
      ["观察", "查询结果显示订单包含两个不同类别的商品。"],
      ["再行动", "模型可以分别查条款，也可以根据已知信息向用户追问。"],
      ["交付", "证据齐全后给出说明，指出每个商品分别适用哪条规则。"],
    ],
  },
] as const

export default function AgentPatterns() {
  const [selected, setSelected] = useState(0)
  const [index, setIndex] = useState(0)
  const pattern = patterns[selected]
  const [actor, action] = pattern.steps[index]
  const last = index === pattern.steps.length - 1

  return (
    <section className="pattern-lab" aria-labelledby="pattern-title">
      <div className="pattern-heading">
        <h2 id="pattern-title">同一个题目，五种运行方式</h2>
        <p>用一家虚构商店的售后问题做示意。选一种方式，看看下一步由谁决定。</p>
      </div>
      <div className="pattern-options" role="group" aria-label="选择运行方式">
        {patterns.map(({ id, label }, position) => (
          <button key={id} type="button" aria-controls="pattern-detail" aria-pressed={selected === position}
            onClick={() => {
              setSelected(position)
              setIndex(0)
            }}>{label}</button>
        ))}
      </div>
      <div className="pattern-detail" id="pattern-detail">
        <div className="pattern-explanation" aria-live="polite">
          <p className="pattern-owner">{pattern.decision}</p>
          <h3>{actor}</h3>
          <p>{action}</p>
        </div>
        <ol className="pattern-route" aria-label="当前方式的执行步骤">
          {pattern.steps.map(([name], position) => (
            <li key={name} aria-current={position === index ? "step" : undefined}>{name}</li>
          ))}
        </ol>
      </div>
      <div className="pattern-footer">
        <div className="pattern-controls" role="group" aria-label="演示控制">
          <button type="button" onClick={() => setIndex(index - 1)} disabled={index === 0}>上一步</button>
          <button type="button" className="next" onClick={() => setIndex(last ? 0 : index + 1)}>
            {last ? "重新演示" : "下一步"}
          </button>
        </div>
        <a className="text-link" href={"#" + pattern.id}>
          读这一节 <span aria-hidden="true">↓</span>
        </a>
      </div>
    </section>
  )
}
