// 计划卡片：识别「计划类」请求 → 构造格式化提示词 → 解析回答为结构化计划渲染
// 从 ChatArea.tsx 拆出（2026-09 重构）。isPlanRequest/PLAN_TOPICS 是前端关键词硬编码，
// 长期方案是后端给结构化 plan 字段（见 docs/前端重构说明.md P2）
import { useCopy } from "@/lib/useCopy";

export const PLAN_KEYWORDS = [
  "计划", "策划", "方案", "安排", "规划", "路线图", "日程", "排期",
  "攻略", "行程", "roadmap", "plan",
];

export function isPlanRequest(q?: string): boolean {
  if (!q) return false;
  const lq = q.toLowerCase();
  return PLAN_KEYWORDS.some((k) => lq.includes(k));
}

export interface PlanTopic {
  name: string;
  hint: string;
}

export const PLAN_TOPICS: { keys: string[]; topic: PlanTopic }[] = [
  {
    keys: ["营销", "发布会", "推广", "上市", "促销", "品牌", "市场", "宣发", "campaign", "活动策划"],
    topic: { name: "营销活动", hint: "时间轴建议按「第1周 筹备期 / 第2周 预热期 / 第3周 爆发期」划分。" },
  },
  {
    // 与服务端 api/chat.py 的 PLAN_TOPICS 同一套词（服务端为准）。
    // 考试名直命中：只报成绩、不带"备考/学习"字样的说法（"我六级473分"）也要认出来，
    // 否则卡片抬头会退回通用的"结构化计划"。
    keys: [
      "学习", "备考", "复习", "考研", "考公", "雅思", "托福",
      "六级", "四级", "四六级", "cet", "gre", "专四", "专八",
      "期末", "期中", "考证", "证书", "刷题", "真题", "单词", "英语",
      "读书", "课程", "培训", "考试", "study",
    ],
    topic: { name: "学习计划", hint: "时间轴建议按「第1周 ~ 第N周」划分，阶段按科目或模块编号。" },
  },
  {
    keys: ["旅行", "旅游", "出游", "自驾", "攻略", "度假", "出差", "trip", "travel"],
    topic: { name: "旅行行程", hint: "时间轴建议按「DAY 1 / DAY 2」或「第1天 / 第2天」划分。" },
  },
  {
    keys: ["健身", "训练", "减脂", "增肌", "跑步", "马拉松", "瑜伽", "运动", "fitness"],
    topic: { name: "健身训练", hint: "时间轴建议按「第1周 ~ 第N周」划分，阶段按训练部位编号。" },
  },
  {
    keys: ["婚礼", "订婚", "求婚", "派对", "聚会", "生日", "wedding"],
    topic: { name: "婚礼派对", hint: "时间轴建议按「筹备期 / 当天 / 收尾」或「第N个月」划分。" },
  },
  {
    keys: ["搬家", "装修", "改造", "布置", "收纳", "move"],
    topic: { name: "搬家装修", hint: "时间轴建议按「第N周」或「打包 / 运输 / 布置」阶段划分。" },
  },
  {
    keys: ["内容", "写作", "文案", "脚本", "公众号", "小红书", "直播", "自媒体", "专栏", "书籍", "论文", "content", "video"],
    topic: { name: "内容创作", hint: "时间轴建议按「第N周」或「选题 / 撰写 / 发布 / 复盘」阶段划分。" },
  },
  {
    keys: ["产品", "开发", "研发", "上线", "迭代", "立项", "需求", "版本", "发布"],
    topic: { name: "产品研发", hint: "时间轴建议按「第N周」或「需求 / 设计 / 开发 / 测试 / 上线」阶段划分。" },
  },
  {
    keys: ["创业", "开店", "经营", "融资", "商业", "公司", "团队", "startup"],
    topic: { name: "创业经营", hint: "时间轴建议按「第N月」或「筹备 / 启动 / 运营」阶段划分。" },
  },
  {
    keys: ["预算", "财务", "理财", "省钱", "采购", "成本", "资金", "budget"],
    topic: { name: "财务预算", hint: "时间轴建议按「第N周」或「盘点 / 规划 / 执行 / 复盘」阶段划分。" },
  },
];

export function detectPlanTopic(q?: string): PlanTopic | null {
  if (!q) return null;
  const lq = q.toLowerCase();
  for (const t of PLAN_TOPICS) {
    if (t.keys.some((k) => lq.includes(k))) return t.topic;
  }
  return null;
}

export function buildPlanPrompt(raw: string, topic: PlanTopic | null): string {
  const hint = topic?.hint ?? "时间轴建议按「第1周 / 第N天 / DAY N」划分，阶段用编号列出。";
  return (
    raw +
    "\n\n【格式要求】请直接输出一份结构化计划，不要解释。格式如下：\n" +
    "第一行：计划标题\n" +
    "时间轴：每行以「第1周 xxx」「第N天 xxx」或「DAY 1 xxx」开头，简短\n" +
    "阶段清单：每行用「1. xxx」编号，标题一行、说明一行\n" +
    hint
  );
}

export function stripPlanHint(text: string): string {
  const i = text.indexOf("\n\n【格式要求】");
  if (i >= 0) return text.slice(0, i);
  return text;
}

interface PlanPhase {
  title: string;
  desc?: string;
}
interface PlanData {
  title: string;
  timeline: string[];
  phases: PlanPhase[];
}

function cleanLine(l: string): string {
  return l
    .replace(/^#{1,6}\s*/, "")
    .replace(/\*\*/g, "")
    .replace(/^[-*•·]\s*/, "")
    .replace(/^>\s*/, "")
    .replace(/^【[^】]*】\s*/, "")
    .trim();
}

export function parsePlan(content: string): PlanData | null {
  const rawLines = content.split("\n");
  const raws: string[] = [];
  const lines: string[] = [];
  for (const raw of rawLines) {
    const line = cleanLine(raw);
    if (line) {
      raws.push(raw.trim());
      lines.push(line);
    }
  }
  if (lines.length < 2) return null;
  const title = lines[0].length <= 60 ? lines[0] : lines[0].slice(0, 60);
  const timeline: string[] = [];
  const phases: PlanPhase[] = [];
  let cur: PlanPhase | null = null;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const raw = raws[i];
    if (
      line.length <= 30 &&
      /(第?[一二三四五六七八九十0-9]{1,3}周|DAY\s*\d{1,2}|第[一二三四五六七八九十0-9]{1,3}天|第[一二三四五六七八九十0-9]{1,3}晚|[0-9]{1,2}月|[0-9]{1,2}日|第[一二三四五六七八九十0-9]{1,3}课时|[0-9]{4}[-年]|[0-9]{1,2}[-/~至—][0-9]{1,2}|筹备期|预热期|执行期|收尾|第[一二三四五六七八九十0-9]{1,3}阶段)/i.test(line)
    ) {
      timeline.push(line);
      continue;
    }
    const isPhase =
      /^(0?[0-9]{1,2}[、.．:：]|[一二三四五六七八九十]{1,3}[、.．:：]|第[一二三四五六七八九十0-9]{1,3}[阶段部分]|步骤\s*[0-9一二三四五六七八九十]{1,3}|[-*•·]\s)/.test(raw);
    if (isPhase) {
      if (cur) phases.push(cur);
      cur = {
        title: line
          .replace(/^0?[0-9]{1,2}[、.．:：]/, "")
          .replace(/^[一二三四五六七八九十]{1,3}[、.．:：]/, "")
          .replace(/^第[一二三四五六七八九十0-9]{1,3}[阶段部分]\s*/, "")
          .replace(/^步骤\s*[0-9一二三四五六七八九十]{1,3}[:：]?\s*/, "")
          .replace(/^[-*•·]\s*/, "")
          .trim(),
      };
    } else if (cur) {
      cur.desc = cur.desc ? cur.desc + " " + line : line;
    }
  }
  if (cur) phases.push(cur);
  if (phases.length === 0 && timeline.length < 2) return null;
  if (!title) return null;
  return { title, timeline, phases };
}

/**
 * 把一条时间轴文案拆成「周号 / 内容」两段，供左标签右内容布局用。
 *
 * 为什么要在前端拆、而不是让模型给结构化字段：
 *   模型写的是人话（「第1周 查本省教资笔试公告」），再要求它输出 JSON
 *   会让出题变脆；这里用一条宽松的正则把**开头的时间标记**认出来就行，
 *   认不出就整段当内容、标签留空 —— 布局退化成单列，不会崩。
 *
 * ★ 2026-12-06：原来整段塞进 nowrap 的 flex 项里，32 字的句子直接撑出画框。
 *   拆开之后，左列周号可以竖向对齐，右列自己折行，两者互不牵连。
 */
const TL_TAG_RE =
  /^((?:第?[一二三四五六七八九十0-9]{1,3}周|DAY\s*\d{1,2}|第[一二三四五六七八九十0-9]{1,3}[天晚课时段部分]|[0-9]{1,2}月[0-9]{1,2}日?|[0-9]{4}[-年][0-9]{1,2}[-月]?[0-9]{0,2}|[0-9]{1,2}[-/~至—][0-9]{1,2}|筹备期|预热期|执行期|收尾))\s*[:：、,]?\s*(.*)$/i;

/**
 * 判定这一行是不是「关键节点」，用来给计划加视觉层级（2026-12-06）。
 *
 * 为什么需要：用户原话是「排版还是不够美观」。把周号对齐之后，
 * 20 多行仍然同等权重 —— 读的人扫不出节奏，也分不清哪几周是
 * 真正的转折（政策确认、期末、笔试、面试），哪几周是常规推进。
 *
 * 判据只认**结果是"动作"的那些词**：考试/笔试/面试/报名/期末/寒假，
 * 以及开头结尾的阶段词。刻意不认「复习」「通读」——那占了绝大多数行，
 * 全标出来等于没标。
 */
const MILESTONE_RE =
  /(笔试|面试|报名|考试|期末|寒假|暑假|开学|政策|大纲|认定|审核|毕业|真题卷|模考)/;

function isPlanMilestone(body: string): boolean {
  return MILESTONE_RE.test(String(body || ""));
}

function splitTimelineRow(text: string): { tag: string; body: string } {
  const m = TL_TAG_RE.exec(String(text || "").trim());
  if (!m) return { tag: "", body: text };
  const body = (m[2] || "").trim();
  // 只有周号、没有正文（比如「筹备期」单独一行）时，标签占满整行更好读
  if (!body) return { tag: "", body: text };
  return { tag: m[1], body };
}

function PlanCard({
  data,
  content,
  topic,
  onCopy,
}: {
  data: PlanData;
  content: string;
  topic: PlanTopic | null;
  onCopy: () => void;
}) {
  const { copied, copy } = useCopy();

  const doCopy = async () => {
    await copy(content);
    onCopy();
  };

  return (
    <div className="plan-card fade-up">
      <div className="plan-eyebrow">PLAN · {topic?.name ?? "结构化计划"}</div>
      <div className="plan-title">{data.title}</div>
      {data.timeline.length > 0 && (
        <div className="plan-timeline">
          {data.timeline.map((t, i) => {
            const split = splitTimelineRow(t);
            return (
              <div
                className={
                  isPlanMilestone(split.body) ? "plan-tl-row is-milestone" : "plan-tl-row"
                }
                key={i}
              >
                <span className="plan-tl-tag">{split.tag}</span>
                <span className="plan-tl-body">{split.body}</span>
              </div>
            );
          })}
        </div>
      )}
      {data.phases.length > 0 && (
        <div className="plan-phases">
          {data.phases.map((p, i) => (
            <div key={i} className="plan-phase">
              <span className="plan-idx">{String(i + 1).padStart(2, "0")}</span>
              <div>
                <div className="plan-phase-title">{p.title}</div>
                {p.desc && <div className="plan-phase-desc">{p.desc}</div>}
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="plan-actions">
        <button className="plan-export" onClick={doCopy}>
          {copied ? "已复制" : "导出计划"} · 复制全文
        </button>
        <span className="plan-hint">可继续追问：把某阶段拆细 / 调整时间</span>
      </div>
    </div>
  );
}

export default PlanCard;
