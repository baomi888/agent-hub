# 14 跨段计算与 Agent 构建资料核查

问题从一张结算单开始。记录一写“交班前登记 416 张”，记录二写“注销 10 张”。系统要找齐两条记录，识别注销意味着扣减，再算出 406。下面把外部证据和本项目推断分开。论文没有测试过 Agent Hub，厂商也没有替我们规定选几段或省多少 Token。

## 论文能指导哪些检查

| 一手资料 | 论文处理的问题 | 可在项目中验证的假设 |
|---|---|---|
| [DROP，NAACL 2019](https://aclanthology.org/N19-1246/) 与 [FinQA，EMNLP 2021](https://aclanthology.org/2021.emnlp-main.300/) | 分散线索上的离散运算，以及用可执行运算步骤描述数值推理 | 分别核验运算数、加减方向和最终数字。若前两者正确而答案错，可另测仅支持限定运算的计算器，计入工具调用开销 |
| [HotpotQA，EMNLP 2018](https://aclanthology.org/D18-1259/) 与 [MuSiQue，TACL 2022](https://aclanthology.org/2022.tacl-1.31/) | 标注支持句，设计确实依赖多条证据的题，避免走捷径 | 用两条事件原句检查输入覆盖。再造删掉关键条件的不可答版本，单测是否拒猜。原句可见不代表模型用对了它 |
| [Lost in the Middle，TACL 2024](https://aclanthology.org/2024.tacl-1.9/) | 改变关键信息位置可能影响问答和检索表现 | 固定长度、事实和问题，只移动事实位置。当前整页与精简同时改变长度和位置，无法归因于位置 |
| [Sufficient Context](https://arxiv.org/abs/2411.06037) 与 [Google Research 解读](https://research.google/blog/deeper-insights-into-retrieval-augmented-generation-the-role-of-sufficient-context/) | 区分上下文能否支撑答案和模型能否利用上下文 | 先检查精简前后证据是否充分，再测开关差异。两句都在只是合成票务题的检查方法，不能直接替代真实知识库的充分性判断 |
| [IterCOMP，ACL 2026](https://aclanthology.org/2026.acl-long.1559/) | 切分证据，判定能否作答，有针对性地追问并迭代压缩 | 比较整页、一次选段和缺证据才补读的完整成本。额外的判定、补读和失败都应计量 |

## 厂商建议怎样落到当前架构

- [OpenAI 的 Agent 构建指南](https://openai.com/business/guides-and-resources/a-practical-guide-to-building-ai-agents/)建议先建立能力基线，再衡量更省资源的替代方案。对应本项目，保留整页加思考这组，不能只拿精简加思考去赢整页关闭组。
- [Anthropic 的 Agent 构建文章](https://www.anthropic.com/research/building-effective-agents)强调先尝试简单方案，考虑增加复杂度带来的延迟和费用。[上下文工程文章](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)讨论压缩和按需取回。先测一次生成能达到哪里，再决定是否加第二次模型调用。
- [Google ADK 上下文压缩](https://google.github.io/adk-docs/context/compaction/)提供压缩间隔和窗口重叠设置。它应对的是会话边界。知识库内相隔多段的票务变更依赖另一条链，扩大最近对话窗口未必有用。
- [DeepSeek 思考模式](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/)给出开关、强度和工具场景下推理内容的回传要求。本轮只有一次生成。接入多轮工具后，应重新计量回传成本并核对会话隔离。[官方缓存说明](https://api-docs.deepseek.com/zh-cn/guides/kv_cache/)也提示要观察前缀复用。缓存命中可以降价，不能把命中的 Token 从消耗中删掉。

## 下一步应排除的反例

沿用[现有架构核查](10-architecture.md)，在已授权的检索结果上保留来源与版本。先检查原始候选有没有两条事实。若原始候选就缺失，检查补召回。若精简后才缺失，回退到可见原文。若事实齐但运算失败，再比较推理和限定计算。现有稳定前缀与工具按需加载不计为新工作。

下一批应把“有无主体名”和“加或减”交叉设计。当前加法的第二句带团队名，减法没有，恰好丢失的三题都是减法。若只把正确率差解释成模型更擅长加法，就遗漏了检索难度这个混杂因素。用新团队、无效旧版、同名对象和不可答题检查迁移。运行时不能偷看题型或标准答案。这些是研究建议，尚未实现或验证。
