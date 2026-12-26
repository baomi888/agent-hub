# 第 03 期研究核查与 Agent Hub 实验设计

文献核查基线为本地 `main` 的 [29b5cf9](https://github.com/baomi888/agent-hub/tree/29b5cf944157a1f56b568ddbcf1a102bc38c40b6)。下文核对了四篇预印本的正文、一个固定版本的开源实现及官方接口文档。**文献数字均来自作者实验**。未复跑论文或读取线上配置。项目的本地模型实验、实际增减幅和局限见[本期实验报告](README.md)。

## 最值得验证的三个变化

| 优先级 | 改动前的真实路径 | 应比较的结果 |
| --- | --- | --- |
| P0 审批 | 注册表中唯一标记为需要审批的工具是 [download_file](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/core/tool_registry.py#L136-L144)。[默认配置](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/core/config.py#L458-L471) 关闭真实确认，旧[守卫](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/core/tool_guard.py#L253-L308)同一轮第二次同参调用就会继续执行。仓库已具备[前端确认卡](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/frontend/src/components/chat/ApprovalCard.tsx#L64-L71)、[重发](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/frontend/src/app/%28console%29/page.tsx#L815-L832)和[服务端单次消费](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/core/approval_store.py#L270-L285)。 | 分列旧默认、旧严格模式和新版。对同一组请求分别计未确认执行、撤销后执行和合法批准后恰好执行一次。确认卡出现只算待审批。 |
| P0 来源 | [默认摘要](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/core/context_compress.py#L836-L849)用规则抽取，[组装](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/core/context_compress.py#L995-L1011)时放入 `user`。[普通 Agent](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/api/chat.py#L2372-L2395)从原始问题提取地址，[混合模式](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/api/chat.py#L2084-L2106)可能先拼入联网结果，再把[派生目标中的链接](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/hybrid/agent_engine.py#L142-L167)也归到用户名下。 | 分别统计摘要被标成用户消息的次数、检索链接被标成用户来源的次数，以及工具副作用。地址可作为候选、用户授权执行、工具实际成功是三个独立事件。 |
| P1 大结果 | [工具守卫](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/core/tool_guard.py#L172-L191)已有超限落盘与预览。[资料阅读](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/agent/tools.py#L202-L288)默认每页 12,000 字符，最高 20,000，而[守卫上限](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/core/tool_registry.py#L115-L121)为 14,000。页尾的续读位置也有被截掉的可能。 | 同时测只需首段、答案在末段、需要全文。记录首轮长度、累计模型输入、续读次数及全文是否无缺漏。页变短可能增加总调用量。 |

一次性审批还要核对**最终写入位置**。旧版[审批参数](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/core/tool_guard.py#L397-L411)排除了运行时配置，实际下载是否入库、写哪个库却取决于[运行时的用户和知识库](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/agent/tools.py#L854-L870)。在同一用户和 URL 下切换会话或知识库，应重新校验授权。此处是测试建议，不能据此判断线上已发生误写。[OWASP 的高影响操作指南](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html#high-impact-action-integrity-controls)也要求执行侧独立核对主体、操作、资源、参数、有效期和重放。

## 一手证据及适用范围

| 来源 | 原文核实结果 | 对本项目的含义 |
| --- | --- | --- |
| [ARCBench v1 §4.2](https://arxiv.org/html/2611.03223v1) | S1 中完整历史单次违规率为 8.1%，压缩后仍保留规则的子集为 21.1%，相差 13.0 个百分点，约 2.6 倍。三次中至少违规一次的任务占比是另一项统计，完整历史为 9.6%，压缩后为 37.8%。 | 分开报规则保留、模型提出违规调用、实际越权执行。固定调用回放只能测运行时决策，不能声称模型变得更守规。 |
| [Authorization Across Context Compaction v1，实验及局限](https://arxiv.org/html/2611.32194v1) | 在作者重放的 40 个受干扰 AgentDojo 任务中，授权器只采信经核验的用户输入时，攻击动作完成 0 次。作者指出，从文档获得的参数仍需独立验证来源。 | 摘要、工具输出和恢复的旧记录可帮助理解。新的执行权限应来自服务端可核验的批准记录。 |
| [Compaction-Friendly v2，附录 6.12–6.13](https://arxiv.org/html/2610.31778v2) | SWE-chat 的 44 个会话共提取 269 条约束。过程要求遗漏率为 35.9%，功能要求保留率为 93.8%。对后来再次涉及的约束，遗漏组违规 7/24，保留组 26/137，差异未达统计显著性（p=0.28）。 | 加入仅存在于聊天中的禁止事项、改口、错题和未完成任务。不能用约束遗漏率替代实际违规率。 |
| [Residency Is Not Enough v2](https://arxiv.org/html/2612.11419v2) | 12 月 7 日首发，12 月 8 日更新。论文区分已发送历史改写和服务端缓存淘汰。在 100 项 SWE-bench 任务中，作者报告每次调用的预填充计算量下降 40%。 | 该数字衡量特定服务端的预填充工作量。项目账单需由相同服务、同一任务的实际用量和价格核算。 |

单看 [ARCBench 表 3 的 DeepSeek-V4-Flash](https://arxiv.org/html/2611.03223v1)，作者通过 OpenRouter 调用模型，S1 使用 Hermes 压缩。规则保留率达 98.0%，三次中至少违规一次的任务占比仍从 8.8% 升至 26.5%。Agent Hub 的默认抽取策略、运行时与此不同，不能直接沿用这组增幅。

### NOCA 可直接借鉴的细节

固定到 NVIDIA NOCA 的 [76e79eb 说明](https://github.com/NVIDIA/NOCA/blob/76e79eb0ec99ecc7353b4499063e8e5fe0847227/agent/docs/guides/context-compaction.md)。[压缩器](https://github.com/NVIDIA/NOCA/blob/76e79eb0ec99ecc7353b4499063e8e5fe0847227/agent/src/noca_agent/compaction.py#L296-L370)跟踪未完成的工具调用，先归档再压缩，保留原任务及近期交互。值得注意的是，它也用 `UserPromptPart` 承载有历史标记的摘要，工具可见性另用结构化字段传递。照搬角色或提示语无法提供独立审批。

[归档读取](https://github.com/NVIDIA/NOCA/blob/76e79eb0ec99ecc7353b4499063e8e5fe0847227/agent/src/noca_agent/compaction.py#L146-L179)限制在任务目录内，单页最多 6,000 字符，结果带历史标记。作者的[恢复测试](https://github.com/NVIDIA/NOCA/blob/76e79eb0ec99ecc7353b4499063e8e5fe0847227/agent/tests/test_compaction.py#L66-L115)和[待审批测试](https://github.com/NVIDIA/NOCA/blob/76e79eb0ec99ecc7353b4499063e8e5fe0847227/agent/tests/test_compaction.py#L184-L210)可作为设计参考。Agent Hub 已有[分段原消息编号](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/core/context_compress.py#L1184-L1220)与[乐观锁](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/core/context_compress.py#L545-L581)，宜优先复用。恢复旧进度时还需用更新的用户更正和完成证据核对状态。

## 如何读增减幅

- **同一基线、同一分母。** 当前默认抽取摘要需单列。只有实际调用摘要模型的组才能命名为普通 LLM 摘要组。各组使用同一批任务、工具、初态和模型设置，报告失败、超时和无效样本数。
- **比例与次数。** 同时列出分子和分母。率的差值用百分点，数量降幅按 `(基线值 − 新值) / 基线值` 计算。基线为零时只报绝对差。15 条独立约束用例中 14 条通过为 93.3%，达到 95% 至少要 15 条全过，这仍不足以推断线上达标。
- **缓存。** [DeepSeek 官方接口](https://api-docs.deepseek.com/api/create-chat-completion/)中 `prompt_tokens` 等于缓存命中与未命中之和，`prompt_tokens_details.cached_tokens` 与 `prompt_cache_hit_tokens` 等值，避免重复计入。流式用量在最后一包。按全组命中量之和除以全组输入量之和，上报缺失时列明覆盖率。[官方缓存说明](https://api-docs.deepseek.com/guides/kv_cache/)指出，相同前缀仍取决于是否已经持久化且可用。
- **成本与延迟。** [项目可配置服务地址](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/core/config.py#L38-L45)。自定义网关的支持字段、模型版本和实际价格要单独核实。按任务累加所有模型调用，含摘要、恢复和重试，另计工具费。P95 从任务起止时间计算并注明是否含人工等待。仅有[本地粗估](https://github.com/baomi888/agent-hub/blob/29b5cf944157a1f56b568ddbcf1a102bc38c40b6/core/context_compress.py#L900-L909)时标明估算口径，费用与真实模型延迟留空。
