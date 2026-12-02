# 对话内练习接口文档

日期：2026-12-01。版本：v1。本地新增功能的开发契约，供前后端对齐；不是服务器已部署证明。

当前阶段：主流程已在基于 `origin/main@6b940e6` 的代码中实现并通过本地离线验收，包含 `/api/practice`、聊天字段、SSE、历史恢复和题卡；尚未部署。2026-12-02 按用户最新要求补齐 `practice_workshop` 的三个业务函数，并明确公共校验后按题型分流的结构；这些示例不作为生产主流程依赖。验证记录见 `chat-practice-local.md`。

最新 main 状态（`f0c2d4c`）：页面“根据对话生成练习”按钮已移除，自然语言自动出题路由已关闭；显式 `practice` 和 `practice_review` 请求仍保留。本次公共校验 PR 保留此状态，不修改模型适配或重新开放页面入口。下文接口可用于显式调用与离线对接，不能理解为自动出题入口已经上线。

基线修正：此前接口草案参考了本地旧分支的后台聊天协议；最新 main 没有后台注册表、流重订阅或停止 HTTP 端点。本次沿用 main 的连接取消式 SSE，不引入旧分支改造。下述接口表、消息恢复和取消语义已据实际代码对齐。

依据：`chat-practice-v1.md`、`chat-practice-v2.md`。冲突时采用第二轮约定：默认 JSON mode 开启、结构化评阅、持久化去重。本文先固定接口，再按接口生成代码；实际验证结果另记在 `chat-practice-local.md`。

## 1. 沿用项目约定

| 项目 | 约定 |
| --- | --- |
| 后端目录 | `api/` 接 HTTP；`service/` 编排用例；`core/` 放契约、规则、SQLite |
| 前端目录 | `frontend/src/lib/` 放 API/协议；`components/chat/` 放题卡 |
| 路径 | 保留 `/api/chat/stream`、`/api/sessions/{sid}/`；新增 `/api/practice/...` |
| 命名 | HTTP JSON 使用现有 `snake_case`；React 内部可用 `camelCase` |
| 认证 | 复用登录 Cookie 和 `get_current_user`，前端 `credentials: "include"` |
| 用户归属 | 服务端从登录态获取；请求体不接收 `owner`、`user_id` |
| 普通响应 | 沿用现有直接返回 JSON 对象的方式，不新增 `code/data/msg` 包装 |
| 错误 | 沿用 `{"detail":"说明"}`；字段校验 422 可返回 FastAPI 的 detail 数组 |
| 聊天传输 | 继续 fetch POST + SSE；用户停止通过现有 AbortController 取消连接 |

普通聊天不必传新增字段；历史消息没有题卡时 `parts: []`。不改现有消息 ID、turn_id、run_id 的含义。

## 2. 接口清单

| 方法 | 路径 | 变更 | 用途 | 是否调用模型 |
| --- | --- | --- | --- | --- |
| POST | `/api/chat/stream` | 扩展 | 普通聊天、生成练习、评阅 | 出题/评阅需要 |
| POST | `/api/practice/{sid}/{artifact_id}/attempts` | 新增 | 确认并保存答案 | 否 |
| GET | `/api/practice/{sid}/{artifact_id}/attempts/{attempt_id}` | 新增 | 读取一次作答和评阅回执 | 否 |
| POST | `/api/practice/{sid}/{artifact_id}/export` | 新增 | 将已确认答案写入选定的自有知识库 | 只用原有向量化链路 |
| GET | `/api/sessions/{sid}/` | 扩展响应 | 恢复历史题卡和正式作答 | 否 |
| GET | `/api/kb/` | 复用 | 前端列出我的知识库供选择 | 否 |
| POST | `/api/kb/create` | 复用 | 用户主动创建资料库 | 否 |

新增接口路径不带末尾斜杠；会话详情沿用已有末尾 `/`。

## 3. 身份和公共类型

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `sid` | string | 会话 ID |
| `message_id` | integer | 已落库的助手消息 ID |
| `artifact_id` | string | 一组冻结题目的 ID |
| `part_id` | string | 这组练习在原消息里的部件 ID；前端合并键 |
| `question_id` | string | 组内题号，如 `q1`，不可单独跨组定位 |
| `attempt_id` | string | 客户端生成的提交 ID，同时用作幂等键 |
| `revision` | integer | 固定为 1，本期不提供原地改题 |
| `review_version` | integer | 服务端递增的回执版本；旧版本不能覆盖新版本 |

### 3.1 PracticePart：公开题卡

```json
{
  "type": "practice",
  "part_id": "part_example",
  "artifact_id": "practice_example",
  "revision": 1,
  "title": "Python JSON 自测",
  "introduction": "根据刚才的对话练习两道题。",
  "questions": [
    {
      "question_id": "q1",
      "kind": "fill_blank",
      "prompt": "将 JSON 字符串转成 Python 对象，应调用 json.___。",
      "options": [],
      "rule": {"answers": ["loads"], "case_sensitive": true},
      "attempts": []
    },
    {
      "question_id": "q2",
      "kind": "short_answer",
      "prompt": "说明 load 与 loads 的区别。",
      "options": [],
      "rule": null,
      "attempts": []
    }
  ]
}
```

每组 1–6 题。`kind` 只有以下三种：

| kind | 作答格式 | 校验与展示 |
| --- | --- | --- |
| `fill_blank` | string | 题干恰好一个 `___`；规则含可接受答案列表和大小写开关 |
| `single_choice` | string，选项 ID | `options` 为 2–6 个 `{id,text}`，ID 唯一；`rule.answers` 恰好一个合法选项 ID |
| `short_answer` | string | `rule: null`；确认前不下发 rubric、example_answer、source_snapshot |

规则判分先去掉首尾空白，不折叠中间空格；填空按开关决定是否忽略大小写。单选使用选项 ID 精确匹配，不能用选项文字或数组位置代替。简答确认后 `correct: null`，含义是尚未作规则评分，不等于答错。

规则题答案会发送到浏览器，适用于日常自测。后台冻结的评分标准与来源快照不可由提交接口修改。

### 3.2 PracticeAttempt：已保存的作答

```json
{
  "attempt_id": "98f89444-e0fc-4ef8-b2b2-7fbec95919b8",
  "question_id": "q1",
  "revision": 1,
  "answer": "loads",
  "correct": true,
  "example_answer": "json.loads 接收 JSON 字符串。",
  "review_status": "idle",
  "review_version": 0,
  "review": null,
  "review_message_id": null
}
```

`answer` 保存用户确认的原文；判分时才 trim。`example_answer` 在确认接口和之后的历史/回执中可见。每题的 `attempts` 按提交顺序排列，最后一项为最新作答；修改答案必须保留旧记录。

### 3.3 PracticeAssessment：结构化评阅

```json
{
  "verdict": "partial",
  "feedback": "你正确说明了 loads 接收字符串，还需要补充 load 从文件对象读取。",
  "reference_answer": "load 从文件对象读取 JSON；loads 解析字符串中的 JSON。"
}
```

`verdict` 只允许 `correct / partial / incorrect / uncertain`；`feedback` 和 `reference_answer` 都必须非空。`uncertain` 表示资料不足或无法可靠判断；前端显示文字，不将它强行换算成分数。

### 3.4 PracticeDraft / PracticeQuestion：内部草案契约

这组类型只用于模型适配器、服务和仓储，不是浏览器可提交的题目修改接口。所有对象禁止额外字段，字段类型严格校验。草案中的字符串先去掉首尾空白；学生提交的 `answer` 原文不使用这套规范化规则。

校验顺序：三种题型共用 Pydantic 字段层，公共类型、必填、长度和首尾空白规则检查一次；通过后按 `kind` 只调用一个专属校验函数。填空检查占位符与规则答案，单选检查选项数量/唯一性/答案映射，简答检查评分标准与示例。每个题型分支不重复公共检查。

| 对象/字段 | 类型与约束 | 默认 |
| --- | --- | --- |
| Draft.title | 非空 string，最多 200 字符 | 必填 |
| Draft.introduction | 非空 string，最多 8000 字符 | 必填 |
| Draft.questions | Question 数组，1–6 项；组内 question_id 唯一 | 必填 |
| Question.question_id | 非空 string，最多 200 字符 | 必填 |
| Question.kind | fill_blank / single_choice / short_answer | 必填 |
| Question.prompt | 非空 string，最多 8000 字符 | 必填 |
| Question.options | 最多 6 项；每项 id 非空最多 200 字符，text 非空最多 8000 | [] |
| Question.answers | 最多 12 个非空 string，每项最多 4000 字符 | [] |
| Question.case_sensitive | boolean；仅填空判分使用，单选始终精确匹配 | true |
| Question.rubric | string，最多 8000 字符；简答必需非空 | "" |
| Question.example_answer | string，最多 8000 字符；简答必需非空 | "" |

三类题的业务约束同 §3.1；填空占位符必须严格为三个下划线 `___`，`____` 不合法。公开投影将规则题的 answers/case_sensitive 放入 rule，简答不公开 rubric、answers、来源快照或未确认时的示例。

## 4. POST /api/chat/stream：新增请求字段

保留现有 `sid/question/top_k/use_kb/use_web/mode/attachments` 等字段和默认值。新增：

| 字段 | 类型 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `practice` | boolean | 否 | false | 显式请求出题；页面按钮当前已移除 |
| `practice_review` | object 或 null | 否 | null | 评阅某次已存库作答，结构见下例 |

### 4.1 出题请求

```json
{
  "sid": "conv_example",
  "question": "根据刚才的对话生成两道练习",
  "practice": true,
  "use_kb": false,
  "use_web": false
}
```

设计上，“考我两个函数”“给我出两道题”可以识别为明确出题意图，普通解释与否定表达不应触发；识别函数仍保留并单独测试。当前 main 已关闭自动路由，这些自然语言请求走普通聊天；只有显式 `practice:true` 才进入练习服务。显式文本出题仍在模式分派之前处理，复用现有问答额度和 LLM 并发名额。

本期不直接从新附件生成可操作题卡：先让原聊天理解附件，再按对话生成。显式出题同时带附件返回 422，避免静默忽略附件。

题目通过格式/业务校验且成功冻结写库，才发送 `practice_ready`。无效结果最多再生成一次；仍失败发 SSE `error`，不展示半成品题卡。

### 4.2 评阅请求

```json
{
  "sid": "conv_example",
  "question": "帮我检查答案",
  "practice_review": {
    "artifact_id": "practice_example",
    "attempt_id": "98f89444-e0fc-4ef8-b2b2-7fbec95919b8"
  }
}
```

`practice` 与 `practice_review` 不可同时启用。评阅引用不能携带附件。只有这次作答已成功显式存入知识库才可评阅；直接请求尚未存库的 attempt 返回 409。

用户只需看到“帮我检查答案”；服务端依据稳定 ID 读取冻结题目、真实答案、rubric 和来源快照，组成评阅输入，不接受客户端传来的评分标准，也不依赖向量检索猜题。

同一 attempt 进行中返回 409；已完成则重放原消息 ID、结果和回执，不插入聊天行，不再次调用模型或扣问答额度。完成重放判断位于 llm_gate.acquire 和 quota.consume 之前，不能被另一任务的并发名额挡住。新的失败重试仍按已有问答规则扣费。

### 4.3 SSE 事件

沿用 `Content-Type: text/event-stream`。每帧格式 `event: 名称\ndata: 单行JSON\n\n`，静默时每 15 秒发送注释心跳。保留现有 `status/token/error/done`，本次不生成 meta/replay_end/cursor，不承诺事件断点重放。新增：

| 事件 | data | 时机 |
| --- | --- | --- |
| `message_start` | `{message_id,user_message_id}` | 聊天消息身份确定后，普通聊天也发送 |
| `practice_ready` | `{message_id,part}` | 一组题成功冻结后 |
| `practice_reviewed` | `{message_id,artifact_id,attempt}` | 评阅写回后；这里 message_id 指原题卡所在消息 |
| `done` 扩展 | 原字段 + `parts`；复用时 `reused:true` | 终态消息快照 |

出题业务事件顺序：`message_start → status → practice_ready → done`，中间允许注释心跳。`done.answer` 为介绍正文，`done.parts` 为完整题卡列表。

评阅业务事件顺序：`message_start → status → token → practice_reviewed → done`，中间允许心跳。结构化 JSON 验证成功后才渲染成可读评语；不逐字展示未校验的原始 JSON。评语仍为后续普通助手消息，`done.message_id` 是评阅消息 ID，`done.parts: []`。

完成重放直接发送 `message_start/practice_reviewed/token/done`。message_start 和 done 同时返回原 message_id 与原 user_message_id；`done.reused:true` 告诉前端将乐观新增的用户/助手气泡分别合并至原消息，不能留下重复气泡。重放 token 额外携带 `replace:true`，token/done.answer 是完整正文，应替换已有评语，不在末尾重复累加。历史是最终恢复依据。

## 5. POST /api/practice/{sid}/{artifact_id}/attempts

确认并保存答案；不调用评阅模型，不自动建库，不自动存库。

```json
{
  "attempt_id": "98f89444-e0fc-4ef8-b2b2-7fbec95919b8",
  "question_id": "q1",
  "revision": 1,
  "answer": "loads"
}
```

| 字段 | 约束 |
| --- | --- |
| `attempt_id` | 非空 string，最长 200；推荐 `crypto.randomUUID()` |
| `question_id` | 非空 string，最长 200，必须属于此 artifact |
| `revision` | integer，必须为冻结 revision 1 |
| `answer` | string，1–4000 字符，去首尾空白后不能为空；单选按 trim 后的值校验合法选项 ID，但保存原文 |

响应 HTTP 200：PracticeAttempt（§3.2）。首次与幂等重试都返回 200。

幂等键按已保存 attempt 身份判断：相同 ID、question_id、revision 和**原始答案**返回原记录；相同 ID 配不同内容返回 409。trim 后相等但原始答案不同仍冲突。修改答案生成新 ID；网络失败重发同一份请求，必须复用原 ID。

浏览器可先显示规则结果，但必须区分“本地检查”和“已保存”；只有 HTTP 200 后才显示正式保存成功。后端独立复核，忽略客户端自行计算的分数。

## 6. GET /api/practice/{sid}/{artifact_id}/attempts/{attempt_id}

无需请求体。响应 HTTP 200：最新 PracticeAttempt。

用于“刷新评阅结果”及响应丢失后的恢复，不调用模型、不扣问答额度。

| review_status | 前端行为 |
| --- | --- |
| `idle` | 已确认答案，尚未评阅 |
| `running` | 评阅进行中，禁用重复询问，可刷新回执 |
| `done` | 展示 review 和 review_message_id |
| `failed` | 保留答案，允许用户显式再次询问 |

服务器每次状态变更递增 `review_version`；前端收到较小版本时丢弃该旧状态。仅过去一段时间不能抢走仍在运行的模型调用。尚未开始的预留超过 60 秒，读取回执或历史时转为 failed，旧令牌失效。进程重启后 streaming 消息沿用现有恢复约定，下一次读取/请求按中断处理。

## 7. POST /api/practice/{sid}/{artifact_id}/export

将一次已确认的作答存入用户选择的自有知识库。

```json
{
  "attempt_id": "98f89444-e0fc-4ef8-b2b2-7fbec95919b8",
  "kb_id": "my_python_kb"
}
```

两字段均为非空 string，最长 200。服务端校验会话、artifact、attempt 与知识库归属，复用 `service.sediment.write_picked`、向量化额度、批次去重和文件登记。

```json
{
  "artifact_id": "practice_example",
  "attempt_id": "98f89444-e0fc-4ef8-b2b2-7fbec95919b8",
  "kb_id": "my_python_kb",
  "imported": 1,
  "skipped": 0,
  "chunks": 1,
  "staged_segments": 0,
  "batch_id": "batch_example",
  "duplicate": false
}
```

成功 HTTP 200；重复存库可为 `duplicate:true`。底层批次重复不代表写入已经完成：本接口还会核实选定库内有对应原文，未确认时返回 409，不解锁评阅。写入内容为题干与用户原始答案，明确标记“尚未经 AI 评阅的练习记录”，不写入 rubric、冻结来源和私有示例答案。

存库失败不得自动发起评阅；成功后前端才发 §4.2。若写库成功但响应丢失，允许重发同一次 export，底层按内容去重。重复完成的评阅不重新扣问答额度；向量化用量仍遵循原服务的记账规则。

## 8. GET /api/sessions/{sid}/：历史扩展

保留现有响应，给 `messages` 的每一行增加 `parts`：

```json
{
  "id": "conv_example",
  "title": "JSON 学习",
  "messages": [
    {
      "id": 101,
      "role": "assistant",
      "content": "根据刚才的对话练习两道题。",
      "status": "done",
      "parts": []
    }
  ],
  "message_count": 1
}
```

上例 `parts` 为空用于展示字段位置；实际练习消息包含 §3.1 的对象和已保存 attempts。查询历史不会重新生成题目。删除原消息/会话/账号时清理练习、作答与评阅；删除评阅消息后清掉原卡回执关联。

未确认输入只在当前组件内，刷新或换设备不保证恢复；已确认答案从服务端恢复。模型历史追加已保存题干与作答摘要，支持后续“解释刚才第二题”；仍受原有历史窗口与压缩限制。

## 9. 错误与失败处理

| 状态 | 场景 | 调用方处理 |
| --- | --- | --- |
| 401 | 未登录/登录失效 | 使用现有重新登录流程 |
| 404 | 资源不存在或不属于当前用户 | 不区分这两种情况；刷新历史 |
| 409 | attempt ID 内容冲突、revision 不一致、评阅进行中、尚未成功存库、旧内部令牌 | 保留答案，按具体 detail 提示；进行中优先查回执 |
| 422 | 字段/题型不合法、空答案、单选 ID 无效、出题/评阅字段冲突或附件不支持 | 修正输入，不自动重试 |
| 429 | 问答/向量化额度或并发限制 | 沿用原提示；并发限制可带 Retry-After |
| 500 | 写库/存储内部失败 | 保留输入，显式重试 |
| SSE error | 已发 200 后模型/校验/写入失败 | 展示 detail，刷新正式状态；不展示半组题 |

开始流前可以返回 HTTP 错误；开始流后无法改 HTTP 状态，使用 SSE error。用户停止或连接断开会取消上游调用并归还并发名额；尚未提交完成的评阅标 failed，答案保留。若完成事务已成功提交，再发生取消也不改写 done 状态；前端通过回执或历史恢复。出题冻结事务已提交但 ready 帧丢失时，历史仍保留完整题卡。

接线时需补齐前端错误信息：现有 streamChat 将 4xx 转成 error 事件时只保留 detail；新增逻辑必须保留 HTTP status，或遇失败统一读取回执，不根据中文提示字符串猜测是否为 409。

## 10. 代码归属与交接

| 文件 | 职责 | 本次分工 |
| --- | --- | --- |
| `core/practice_schema.py` | Pydantic、校验、规则、公开投影 | 我生成完整实现；你在独立练习里手写对应逻辑 |
| `core/practice_migration.py` | 幂等建表与删除触发器 | 我生成 |
| `core/practice_store.py` | 归属、冻结、幂等、评阅令牌与短事务 | 我生成 |
| `service/practice.py` | 厂商无关出题用例 | 我生成 |
| `service/practice_review.py` | 厂商无关评阅用例 | 我生成 |
| `service/practice_deepseek.py` | SchemaPair、提示、解析与一次修复 | 我生成 |
| `service/practice_dependencies.py` | 装配模型与仓储 | 我生成 |
| `api/practice.py` | 确认、回执、存库 | 我生成 |
| `api/practice_review.py` | 出题/评阅的 SSE、配额、取消收尾 | 我生成 |
| `frontend/src/components/chat/PracticeCard.tsx` | 三类题与保存/存库/评阅交互 | 我生成 |
| `practice_workshop/exercises.py` | 三个已完成的独立业务函数 | 2026-12-02 用户交接后补齐，标准库实现，不引入主流程 |

练习文件不被生产主流程导入。你可独立写并跑验收，不会影响主流程运行。

## 11. 模型配置与验收边界

复用 `DEEPSEEK_BASE_URL/DEEPSEEK_API_KEY`；要求 `DEEPSEEK_MODEL=deepseekv4.1flash-1017`，不匹配时报错，不静默切换。`PRACTICE_JSON_MODE=1` 为默认，适配器每请求绑定 `response_format={"type":"json_object"}`，不改共享客户端。

出题与评阅分别配对 `PracticeDraft` / `PracticeAssessment`，contract ID 分别为 `agent_hub.practice.generate.v1` / `agent_hub.practice.assess.v1`。JSON mode、含 JSON 示例的提示和服务端校验的约定依据 [DeepSeek 官方 JSON Output 文档](https://api-docs.deepseek.com/guides/json_mode/)。这不证明指定第三方网关和模型标识已实测兼容。

本地替身测试、真实网关出题/评阅、真实向量库写入和服务器部署分别记录。本文没有宣称第三轮联调已经通过。
