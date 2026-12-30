// 每一课都是可手算的小问题。第一条是小穗的原始猜想，最后一条是独立的判题依据。
// 中间的假设刻意设计成在某些样例上算对，用第二个例子区分碰巧猜中和规则成立。
export type Topic = "mean" | "range" | "path" | "probability";
export type Focus = "why" | "boundary" | "contrast";
export type Values = readonly number[];
export type Transfer = { prompt: string; answer: number; unit: string; reason: string };

export interface Lesson {
  id: Topic;
  name: string;
  subject: string;
  title: string;
  unit: string;
  sketch: string;
  lines: readonly { text: string; retry?: string }[];
  fields: readonly [label: string, min: number, max: number, step: number][];
  initial: Values;
  challenge: string;
  hint: string;
  collision: string;
  correction: string;
  rules: readonly { name: string; predict: (v: Values) => number }[];
  probes: readonly Values[];
  questions: Record<Focus, string>;
  explain: string;
  worked: (v: Values) => string;
  transfer: readonly Transfer[];
}

const mean: Lesson = {
  id: "mean",
  name: "合并均分",
  subject: "统计",
  title: "两个班合起来，平均几分？",
  unit: "分",
  sketch: "甲班 2 人，平均 60 分。乙班 6 人，平均 80 分。",
  lines: [
    { text: "两个班一共有 8 人。", retry: "人数没有算错。接下来，我让每个人的分数占了同样的分量吗？" },
    { text: "两个班各有一个均分，就让它们各占一半。" },
    {
      text: "合并均分是 (60 + 80) ÷ 2 = 70 分。",
      retry: "70 分的确值得怀疑。再往前看，哪一步决定了这个算式？",
    },
  ],
  fields: [
    ["甲班人数", 1, 8, 1],
    ["甲班均分", 40, 100, 10],
    ["乙班人数", 1, 8, 1],
    ["乙班均分", 40, 100, 10],
  ],
  initial: [3, 60, 3, 90],
  challenge: "改动班级数据，让我的平均算法失效。两个班合起来的真实均分是多少？",
  hint: "让两班人数不同，均分也不同。先还原两班的总分，再看它属于多少人。",
  collision: "当人数相同或均分相同时，两种算法会碰巧算出一样的结果。试试让两者都不同。",
  correction: "我得让每个人算一份。先用各班人数乘均分，还原总分，再除以总人数。",
  rules: [
    { name: "两班均分各占一半", predict: ([, a, , b]) => (a + b) / 2 },
    {
      name: "把更大的权重给高分班",
      predict: ([m, a, n, b]) =>
        (Math.max(m, n) * Math.max(a, b) + Math.min(m, n) * Math.min(a, b)) / (m + n),
    },
    {
      name: "把更大的权重给低分班",
      predict: ([m, a, n, b]) =>
        (Math.max(m, n) * Math.min(a, b) + Math.min(m, n) * Math.max(a, b)) / (m + n),
    },
    { name: "按各班实际人数加权", predict: ([m, a, n, b]) => (m * a + n * b) / (m + n) },
  ],
  probes: [
    [6, 50, 2, 90],
    [2, 50, 6, 90],
    [4, 60, 1, 80],
    [2, 90, 3, 40],
    [1, 100, 3, 60],
    [6, 90, 2, 50],
  ],
  questions: {
    why: "如果班级名称变了，每个人对结果的贡献会变吗？",
    boundary: "什么时候两个均分可以直接相加再除以二？",
    contrast: "假如这次人多的是另一个班，我该跟着人数还是分数走？",
  },
  explain: "我把每个班当成一份，忽略了什么？",
  worked: ([m, a, n, b]) => `(${m} × ${a} + ${n} × ${b}) ÷ (${m} + ${n})`,
  transfer: [
    {
      prompt: "小店早上卖出 4 杯果汁，每杯 12 元。下午卖出 6 杯，每杯 7 元。全天平均每杯卖了多少钱？",
      answer: 9,
      unit: "元",
      reason: "总收入为 4 × 12 + 6 × 7 = 90 元，一共卖出 10 杯，平均每杯 9 元。",
    },
    {
      prompt: "社团先清点了 3 箱书，平均每箱 26 本。又收到 7 箱，平均每箱 16 本。现在平均每箱多少本？",
      answer: 19,
      unit: "本",
      reason: "共有 3 × 26 + 7 × 16 = 190 本，分在 10 箱里，每箱平均 19 本。",
    },
    {
      prompt:
        "一辆车先以每小时 45 公里的速度行驶 2 小时，再以每小时 75 公里的速度行驶 1 小时。全程平均时速是多少？",
      answer: 55,
      unit: "公里/时",
      reason: "总路程 45 × 2 + 75 × 1 = 165 公里，用时 3 小时。165 ÷ 3 = 55。",
    },
    {
      prompt: "课程前 4 次作业平均 85 分，后 2 次作业平均 70 分。每次作业权重相同。六次平均多少分？",
      answer: 80,
      unit: "分",
      reason: "(4 × 85 + 2 × 70) ÷ 6 = 80。权重来自作业次数。",
    },
  ],
};

const range: Lesson = {
  id: "range",
  name: "循环边界",
  subject: "Python",
  title: "这段循环到底跑几次？",
  unit: "次",
  sketch: "for i in range(2, 10, 2):    print(i)",
  lines: [
    { text: "从 2 开始，每次增加 2。", retry: "起点和步长都找对了。留意什么时候停止。" },
    { text: "依次会遇到 2、4、6、8。", retry: "这四个值都小于 10。再看我接下来打算打印什么。" },
    { text: "下一步刚好到 10，所以 10 也会打印，一共 5 次。" },
  ],
  fields: [
    ["起点", 0, 5, 1],
    ["终点", 6, 16, 1],
    ["步长", 2, 5, 1],
  ],
  initial: [1, 10, 2],
  challenge: "调整参数，找出一个我会多算一次的 range。它实际会打印几次？",
  hint: "试着让起点加上整数个步长后刚好等于终点。把严格小于终点的值数一遍。",
  collision: "这组数会跨过终点，两种算法数到了一样多的值。试试让步子恰好踩在终点。",
  correction: "正步长的 range 包含起点，不包含终点。每次打印前都要检查当前值是否仍小于终点。",
  rules: [
    { name: "刚好到终点也计入", predict: ([a, b, s]) => Math.floor((b - a) / s) + 1 },
    { name: "只数走完的整步", predict: ([a, b, s]) => Math.floor((b - a) / s) },
    { name: "数所有小于终点的取值", predict: ([a, b, s]) => Math.ceil((b - a) / s) },
  ],
  probes: [
    [2, 13, 3],
    [0, 9, 4],
    [3, 10, 5],
    [1, 11, 2],
    [2, 14, 4],
  ],
  questions: {
    why: "起点本身算一次，还是走完第一步才算一次？",
    boundary: "如果终点恰好落在步子上，它会被打印吗？",
    contrast: "假如最后一步会跨过终点，按整步数来算还靠谱吗？",
  },
  explain: "我应该在打印之前检查哪个条件？",
  worked: ([a, b, s]) =>
    `打印 ${Array.from({ length: Math.ceil((b - a) / s) }, (_, i) => a + i * s).join("、")}，下一项已经达到或越过 ${b}`,
  transfer: [
    {
      prompt: "一台记录仪从第 3 秒开始，每 4 秒记一条，到第 20 秒之前停止（不含第 20 秒）。一共记几条？",
      answer: 5,
      unit: "条",
      reason: "记录发生在第 3、7、11、15、19 秒。下一个时刻 23 已越界。",
    },
    {
      prompt: "分页脚本按 range(5, 35, 6) 逐批读取。每个起始位置读取一批，一共读几批？",
      answer: 5,
      unit: "批",
      reason: "起始位置是 5、11、17、23、29。终点 35 不取。",
    },
    {
      prompt: "从编号 4 开始，每隔 3 个编号抽一个样本，编号必须小于 24。样本数是多少？",
      answer: 7,
      unit: "个",
      reason: "取 4、7、10、13、16、19、22，下一项 25 不取。",
    },
    {
      prompt: "程序执行 for t in range(0, 42, 7) 时，每轮安排两次采样。一共安排多少次采样？",
      answer: 12,
      unit: "次",
      reason: "t 取 0、7、14、21、28、35，共 6 轮。每轮 2 次，合计 12 次。",
    },
  ],
};

const path: Lesson = {
  id: "path",
  name: "最短路线",
  subject: "算法",
  title: "直达就一定更快吗？",
  unit: "分钟",
  sketch: "去图书馆，直达要 9 分钟。经过食堂需要 3 + 2 分钟，经过操场需要 4 + 3 分钟。",
  lines: [
    { text: "直达只走一段，另外两条路线各走两段。", retry: "路段的数量没数错。再想想我们想节省什么。" },
    { text: "要让时间最短，挑路段数最少的就行。" },
    { text: "我选直达，9 分钟后到图书馆。", retry: "直达确实要 9 分钟。哪一步让这条路线胜出了？" },
  ],
  fields: [
    ["直达", 1, 12, 1],
    ["到食堂", 1, 6, 1],
    ["食堂到馆", 1, 6, 1],
    ["到操场", 1, 6, 1],
    ["操场到馆", 1, 6, 1],
  ],
  initial: [5, 2, 4, 4, 3],
  challenge: "调整路段用时，设计一条比直达快、且唯一最快的路线。最快到馆要几分钟？",
  hint: "把直达时间调高。两条绕行路线都要把前后两段相加，再比较三条路线。",
  collision: "直达仍然是最快的路线之一。让一条绕行路线的总时间严格小于直达。",
  correction: "路段有不同的用时。我得先把每条路线的用时加起来，再从所有可选路线中找最小值。",
  rules: [
    { name: "只看路段数，选直达", predict: ([d]) => d },
    { name: "只比较直达和食堂路线", predict: ([d, a, b]) => Math.min(d, a + b) },
    { name: "只比较直达和操场路线", predict: ([d, , , a, b]) => Math.min(d, a + b) },
    { name: "比较三条路线的总用时", predict: ([d, a, b, c, e]) => Math.min(d, a + b, c + e) },
  ],
  probes: [
    [8, 5, 5, 2, 1],
    [8, 2, 1, 5, 5],
    [6, 3, 4, 2, 3],
    [12, 5, 1, 6, 5],
    [4, 4, 4, 3, 3],
  ],
  questions: {
    why: "我要比较的是经过几段路，还是每条路合计花多久？",
    boundary: "如果所有路段耗时都相同，能直接数路段吗？",
    contrast: "如果只比较直达和上次最快的路线，会漏掉哪种可能？",
  },
  explain: "去图书馆时，我该怎样比较不同路线？",
  worked: ([d, a, b, c, e]) =>
    `直达 ${d} 分钟，经食堂 ${a} + ${b} = ${a + b} 分钟，经操场 ${c} + ${e} = ${c + e} 分钟`,
  transfer: [
    {
      prompt:
        "快递直送费用为 28 元。经东站要付 9 元和 15 元，经西站要付 12 元和 7 元，此外中转都另收 3 元。最低总费用是多少？",
      answer: 22,
      unit: "元",
      reason: "直达 28 元，东站 9 + 15 + 3 = 27 元，西站 12 + 7 + 3 = 22 元。",
    },
    {
      prompt:
        "视频直传用时 18 秒。经节点甲要 8 秒和 6 秒，经节点乙要 4 秒和 10 秒。每次中转都需另等 5 秒。最快需要多少秒？",
      answer: 18,
      unit: "秒",
      reason: "两条中转路线都要 19 秒。计入等待后直传最快。",
    },
    {
      prompt:
        "直达列车耗时 75 分钟。经甲站两段分别是 20 和 25 分钟，经乙站是 12 和 40 分钟。中转都要另等 8 分钟。最快要多久？",
      answer: 53,
      unit: "分钟",
      reason: "直达 75 分钟，经甲 53 分钟，经乙 60 分钟。首段最短的路线未必全程最快。",
    },
    {
      prompt:
        "买教材直邮共 53 元。方案甲收书费 39 元和运费 9 元，方案乙收书费 42 元和运费 4 元。两种方案都另收 2 元包装费。最低花费是多少？",
      answer: 48,
      unit: "元",
      reason: "甲共 50 元，乙共 48 元，均比 53 元低。",
    },
  ],
};

const probability: Lesson = {
  id: "probability",
  name: "条件概率",
  subject: "概率",
  title: "通过的人里，有多少参加了答疑？",
  unit: "%",
  sketch: "答疑组有 8 人，其中 6 人通过考试。另有 4 位没有参加答疑的同学通过了考试。",
  lines: [
    { text: "要找通过者中的答疑比例，我先圈出参加答疑的 8 人。" },
    {
      text: "这 8 位同学里有 6 人通过了考试。",
      retry: "这条人数信息符合题意。不过我们是从哪一群人里抽一个人？",
    },
    { text: "我会算出 6 ÷ 8，也就是 75%。", retry: "这个除法本身没错。回到确定分母的那一步看看。" },
  ],
  fields: [
    ["答疑且通过", 1, 8, 1],
    ["未答疑但通过", 1, 8, 1],
    ["答疑未通过", 1, 8, 1],
    ["未答疑未通过", 1, 8, 1],
  ],
  initial: [4, 2, 2, 3],
  challenge: "改动表格，让两个方向的条件概率不同。随机抽取一名通过者，他参加过答疑的概率是多少？",
  hint: "让只参加答疑和只通过考试的人数不同。先筛出所有通过者，再数其中的答疑者。",
  collision: "通过人数与参加答疑人数恰好相同。改动只具备其中一个条件的人数。",
  correction: "先确定已经知道的条件。既然抽到的是通过者，分母就是所有通过者的人数。",
  rules: [
    { name: "总用答疑人数做分母", predict: ([a, , c]) => (100 * a) / (a + c) },
    { name: "用较小的群体作分母", predict: ([a, b, c]) => (100 * a) / (a + Math.min(b, c)) },
    { name: "用较大的群体作分母", predict: ([a, b, c]) => (100 * a) / (a + Math.max(b, c)) },
    { name: "用已知条件限定的通过人数", predict: ([a, b]) => (100 * a) / (a + b) },
  ],
  probes: [
    [3, 1, 7, 2],
    [3, 7, 1, 2],
    [2, 3, 6, 5],
    [6, 4, 2, 3],
    [5, 3, 3, 6],
  ],
  questions: {
    why: "抽人之前已经知道了哪件事？这对分母有什么影响？",
    boundary: "两组人数碰巧相同，就能说两个问题完全一样吗？",
    contrast: "如果只增加没通过考试的答疑者，这个比例会变吗？",
  },
  explain: "我把哪两个条件的方向弄反了？",
  worked: ([a, b]) => `通过的 ${a + b} 人中有 ${a} 人参加答疑，比例为 ${a} ÷ (${a} + ${b})`,
  transfer: [
    {
      prompt:
        "图书馆有 60 名志愿者，其中 18 名会手语。全校一共 45 名同学会手语。从会手语的同学中随机选一人，是图书馆志愿者的概率是多少？",
      answer: 40,
      unit: "%",
      reason: "候选人是会手语的 45 人。其中 18 人是志愿者，18 ÷ 45 = 40%。",
    },
    {
      prompt:
        "社团有 40 名成员，其中 12 人是新生。新生里有 9 人报名比赛，老成员里有 21 人报名。从报名者中随机选一人，是新生的概率是多少？",
      answer: 30,
      unit: "%",
      reason: "报名的有 9 + 21 = 30 人，其中 9 人是新生，9 ÷ 30 = 30%。",
    },
    {
      prompt:
        "工作室有 24 人学设计，16 人学编程，8 人两者都学。从学编程的人中抽取一人，也学设计的概率是多少？",
      answer: 50,
      unit: "%",
      reason: "已知从 16 名学编程的人中抽取，其中 8 人也学设计。8 ÷ 16 = 50%。",
    },
    {
      prompt:
        "校车上有 15 名研究生，其中 6 人坐靠窗座位。另外有 18 名本科生坐靠窗座位。车上只有这两类学生。从靠窗座位的学生中随机抽一位，抽到研究生的概率是多少？",
      answer: 25,
      unit: "%",
      reason: "靠窗的共有 6 + 18 = 24 人，研究生占 6 ÷ 24 = 25%。",
    },
  ],
};

export const LESSONS: Record<Topic, Lesson> = { mean, range, path, probability };
export const topics = Object.keys(LESSONS) as Topic[];
