# 对话练习本地实现计划

> 执行方式：按 subagent-driven-development 划分实现与审查任务；在最新 main 的隔离工作区实现，验证后按用户授权直接推送 main，不部署；不改用户的个人练习文件。

**目标：** 依据 `docs/chat-practice-v1.md` 和覆盖其旧约定的 `docs/chat-practice-v2.md`，补齐本地完整主流程，并提供独立手写练习与验收测试。

**架构：** Pydantic 契约与 SQLite 仓储独立；出题与评阅用例依赖 Protocol；DeepSeek 参数、schema、示例和解析器由适配器配对。聊天入口在模式分派前识别明确出题意图，普通聊天保持既有路径。题卡使用稳定 message/artifact/question/attempt 身份恢复。

**技术：** 现有 FastAPI、SQLite、Pydantic、ChatOpenAI、React/Next.js。无新增生产依赖。

**最新授权：** 用户已要求完整开发代理负责的主流程并直接推送 main，不部署；不修改或代写 practice_workshop 的用户练习。基于 origin/main 6b940e6 的应用托管隔离工作区开发，仅提交本任务变更。

## 任务与验收

- [x] 1. `core/practice_schema.py`、`core/practice_migration.py`、`core/practice_store.py`：先写题目、公开投影、归属、冻结、并发幂等、评阅令牌和删除清理测试，再实现。旧库幂等迁移；模型调用不占数据库事务。
- [x] 2. `service/practice.py`、`service/practice_review.py`、`service/practice_deepseek.py`、`service/practice_dependencies.py`：先测替身注入、契约混用/截断/空白/重试，再实现；固定模型、逐请求 JSON mode，确认答案不评阅。
- [x] 3. `api/practice.py`、`api/practice_review.py`、`api/sse_protocol.py` 和现有聊天/历史入口：先测真实 HTTP/SSE；接归属、额度、并发名额、取消清理、已完成重放和精确上下文。存库成功才允许评阅。
- [x] 4. `frontend/src/components/chat/PracticeCard.tsx` 及消息/SSE/历史接线：题卡支持三类题、本地规则结果与正式保存状态、失败复用 attempt ID、显式选库询问、刷新回执、恢复和重复帧合并。Node/TypeScript/ESLint/浏览器与无单引号路径的生产构建通过。
- [x] 5. `practice_workshop/`：独立保留题目校验、规则判分、幂等判断的待填函数；默认主流程不导入它们。提供不用模型/数据库的 23 项验收测试与入门说明，未填写时明确报告未完成。参考实现校验 23 项通过。
- [x] 6. `tools/verify_practice_model.py`：离线契约检查与显式真实网关检查；真实调用不在普通自动测试中发生。
- [x] 7. 规格与质量审查后修复删除归属、注销清理、存库占位、生成上下文、预留恢复、意图误触发和响应头失败清理问题；225 项相关回归通过，验证与限制见 `docs/chat-practice-local.md`。

## 固定接口

公开题卡 `type=practice`，含 `part_id/artifact_id/revision/title/introduction/questions`；题型为 `fill_blank/single_choice/short_answer`。题目含 `question_id/kind/prompt/options/rule/attempts`。规则答案仅规则题公开，简答的 rubric/source/example 在确认前私有。

提交：`POST /api/practice/{sid}/{artifact_id}/attempts`（attempt_id/question_id/revision/answer）。存库：同前缀 `/export`（attempt_id/kb_id）。回执：同前缀 `/attempts/{attempt_id}`。评阅复用 `/api/chat/stream` 的 `practice_review={artifact_id,attempt_id}`。

消息事件：`message_start`、`practice_ready`、`practice_reviewed`，`done` 携带 `parts`。沿用最新 main 的连接取消式 SSE；本次不加入旧分支后台注册表，不重建 RunStore。
