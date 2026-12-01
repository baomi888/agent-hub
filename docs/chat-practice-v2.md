# 对话练习第二轮：低耦合与 DeepSeek 契约配对

日期：2026-12-01。实现分两轮完成；准备 PR 时已对齐 main `800ec6e`。实际模型网关联调尚未完成。

## 模块边界

“高松耦”按模块内高内聚、模块间低耦合实现：

| 模块 | 依赖与职责 |
| --- | --- |
| `core/practice_schema.py` | 厂商无关的题目、作答、评阅结果与公开视图 |
| `service/practice.py` | 出题用例，仅依赖生成器和仓储 Protocol；不读取 DeepSeek 配置 |
| `service/practice_review.py` | 评阅用例，仅依赖评阅器和仓储 Protocol |
| `service/practice_deepseek.py` | 唯一的 DeepSeek 模型标识、请求参数、提示词、schema/示例/解析器适配 |
| `service/practice_dependencies.py` | 组合根：装配配置、DeepSeek 适配器和 SQLite 仓储 |
| `core/practice_store.py` | 短事务、归属、冻结、作答、评阅状态和幂等；不调用模型 |
| `api/practice_review.py` | 配额、SSE 与取消清理；不构造模型 JSON |
| 前端题卡 | 只读取公开业务结果，不识别 DeepSeek 原始响应 |

新增架构测试禁止业务服务导入 FastAPI、LangChain、SQLite 或 DeepSeek 实现。
另外使用完全独立的假生成器/仓储运行业务服务，验证模型来源来自注入的适配器。
没有引入新的 Agent 框架或生产依赖。

## DeepSeek 专属配对

固定模型：`deepseekv4.1flash-1017`。部署配置若是其他标识，适配器明确报错，不静默切换。

| 用途 | 契约标识 | schema、示例和解析器的共同类型 |
| --- | --- | --- |
| 出题 | `agent_hub.practice.generate.v1` | `PracticeDraft` |
| 评阅 | `agent_hub.practice.assess.v1` | `PracticeAssessment` |

每组 `SchemaPair` 从同一 Pydantic 类型生成 JSON Schema、合法示例和响应解析器。
出题结果不能通过评阅解析器，评阅结果也不能当题卡使用；两条路径都做业务校验。
评阅结论为 `correct / partial / incorrect / uncertain`，同时要求反馈和参考表达。

请求沿用 Chat Completions，默认逐请求绑定 `response_format={"type":"json_object"}`。
这是 [DeepSeek 官方 JSON Output 接口](https://api-docs.deepseek.com/guides/json_mode/)；
schema 与示例放在提示中，由服务器验证。它不是供应商保证的原生 JSON Schema 约束解码。
没有把其他 API 的 `json_schema`、Responses 格式或 OpenAI strict 选项混入该调用。

默认 `PRACTICE_JSON_MODE=1`，不支持 JSON mode 的兼容网关可明确设为 0，仍保留完整校验。
两种配置都不会自动换模型，也不会修改全局缓存的 ChatOpenAI 实例。
空白、截断、错误字段或契约不匹配最多重新生成一次，不向前端下发原始 JSON。

## 评阅状态与重试

1. 确认答案仍只保存作答、显示示例，不调用模型。
2. 用户点击“存入知识库并询问”后复用原沉淀服务存库，成功后才请求评阅。
3. 后端按 attempt 原子领取评阅权；同一作答进行中返回 409，不再启动一份评阅。
4. 结构化结果通过校验后，将聊天正文、原卡回执和完成状态在同一事务内写入。
5. 已完成的重复请求复用原消息 ID 和结果，不新增聊天行、不调用模型、不再扣问答额度。
6. 失败或取消时原答案保留，回执标为失败；显式重试取得新的内部令牌。
7. 每次写回校验令牌，旧调用晚返回时不能覆盖新结果；仅超时不会抢走仍在执行的模型调用。

内部 `practice_reviews` 是练习评阅的去重记录，不替代既有聊天 ID、工具审批 turn_id 或 hybrid run_id。
尚未开始模型调用的预留记录超过 60 秒可重新领取，但旧令牌之后无法开始或写回。
进程重启沿用现有会话层将 streaming 消息标成 interrupted；用户再次请求时才能重新评阅。
这依赖现有单机 SQLite/会话恢复约定，多主机运行需要另行设计任务所有权。

不能保证供应商层面的 exactly-once 计费：例如供应商已完成、但结果尚未落库时进程崩溃，
重试可能再次调用模型。已提交完成记录的网络重试则直接复用，不需要重新评阅。

## 界面与恢复

原题卡显示进行中、失败或完成的状态，提供“刷新评阅结果”。
`GET /api/practice/{sid}/{artifact_id}/attempts/{attempt_id}` 按归属返回这次已保存的作答与回执。
刷新结果不调用模型；进行中禁止重复询问，失败保留答案并允许再次询问。
`review_version` 防止旧状态快照覆盖新回执；服务端复用结果时前端合并已有消息，避免重复气泡。

删除原题/会话/账号时沿原删除链路清理评阅记录；删除评阅消息也清掉原题卡上的相关结果。
原题和评分标准始终按稳定 ID 读取，不依赖向量检索猜测用户回答的是哪道题。

## 验证

已验证实际 HTTP/SSE 与 SQLite 的并发去重、完成重放、配额失败清理、模型失败重试、
取消关闭模型并归还名额、过期预留令牌、重启后恢复、旧响应隔离与归属/删除。
DeepSeek 适配器测试覆盖 schema 配对、空白修复、截断拒绝、不同契约混用拒绝及固定模型校验。
真实题卡的浏览器测试验证桌面/窄屏输入、评阅中禁止重复询问、刷新回执和刷新页面恢复。
本轮新增及相关回归共 92 项后端测试、4 项前端协议测试通过，TypeScript 与改动文件的 ESLint 检查通过。
浏览器测试还覆盖“后端已完成、评阅响应丢失”时通过回执接口恢复，测试使用本地 HTTP 替身。

```bash
python -m pytest -q tests/test_practice_contracts.py tests/test_practice_review.py tests/test_chat_practice.py tests/test_practice_generator.py
node --test frontend/tests/practice.test.mjs
python tools/verify_practice_model.py --schema-only
```

最后一条为离线契约检查，无需密钥。实际网关验证仍使用 `python tools/verify_practice_model.py`。
当前环境没有模型密钥，未声称已验证该具体网关的 JSON mode、真实出题或评阅质量。
真实向量库写入和正式部署仍需在已配置环境验收。
