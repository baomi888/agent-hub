# 对话练习本地实现与验收

初版日期：2026-12-01，开发基线 origin/main@6b940e6，已提交为 65b6957。后续更新：2026-12-02 公共校验与题型分流采用独立 PR，见文末；不部署。

初版未引入用户练习文件。用户随后要求代理接手未完成的三个函数，因此本次 PR 纳入已完成的 practice_workshop 示例和验收；仍不作为生产主流程依赖。原 C:/biancheng/agent-hub 工作区的初稿保留。实现说明见 [chat-practice-handwork.md](chat-practice-handwork.md)。

## 实现范围

- 沿用 api/ → service/ → core/ 与现有聊天 UI 结构，接口见 [chat-practice-api.md](chat-practice-api.md)。
- 支持 1–6 题的填空、单选、简答；自然语言明确出题和“根据对话生成练习”共用服务。
- 题目冻结、原始作答保存、重试幂等、归属校验、历史题卡和已确认作答恢复。
- 确认答案只保存并展示示例；显式选自有知识库存入成功后才评阅。批次重复还须确认目标库内已有正文，不能将进行中的占位当作写入完成。
- 评阅按 attempt 领取权，已完成请求复用原消息和回执；失败/取消可显式重试，旧令牌不能覆盖新结果。过期但未开始的预留在读取时恢复为 failed。
- 评阅正文、结构化回执与完成状态原子提交；响应头失败、连接取消及提交过程中的取消均有清理路径。已完成事务不会因后续断连被改成失败。
- 删除原消息/会话/账号时清理练习数据；删除评阅消息清除回执关联。修复了旧会话删除函数在归属判断前删除消息的问题。
- 模型适配器固定指定模型，schema/示例/解析器来自同一类型；默认逐请求 JSON mode，一次无效输出修复，不增加生产依赖。
- 新增模型离线验证工具、题卡浏览器验收工具，并将练习测试接入既有 CI。

## 基线与兼容说明

此前 API 草案引用了原本地分支的后台聊天能力。最新 main 使用连接取消式 SSE，没有后台注册表、流重订阅端点或停止 HTTP 端点。本次保留最新 main 行为，修正接口文档，不带入旧分支的其他改造。

持久化恢复通过会话详情和作答回执读取完成，不承诺浏览器刷新后继续运行模型或事件断点重放。来源快照最多 16000 字；长对话的模糊题目指代仍受历史窗口限制。

## 本次实际验证

| 检查 | 结果 |
| --- | --- |
| 练习与相关聊天/心跳/取消/沉淀/删除回归 | 225 项通过 |
| 仓库 CI 原有 Python 离线子集 | 131 项通过；与上一行存在重叠，不相加为独立用例总数 |
| Node 题卡状态/规则/消息去重测试 | 6 项通过 |
| TypeScript、改动前端文件 ESLint | 通过 |
| 本次改动 Python 文件 ruff 0.17.3 | 通过 |
| verify_practice_model.py --schema-only | 两组契约均通过 |
| 实际 PracticeCard + API/SSE 包装器浏览器测试 | 桌面 1280px / 手机 390px 通过，页面异常 0，无横向溢出 |
| Next.js 生产构建 | 无单引号的隔离临时路径构建通过，28 个页面成功生成 |

浏览器测试使用本地 HTTP 替身，覆盖保存失败复用 ID、改答案新 ID、单选、简答确认不调用评阅、存库失败阻断、进行中防重、刷新回执、响应丢失恢复、旧版本隔离、页面恢复、无资料库引导和模型文本不作为 HTML 执行。真实 SQLite/鉴权/SSE 在后端测试中独立验证。

Windows 原工作树路径中的单引号导致 Next metadata route loader 生成的 favicon 模块语法错误；同一份前端源码复制到无单引号的 .scratch 构建目录后通过。没有为此更改业务源码或 Next 依赖。

仓库全量 ruff 仍报告 14 项既存问题；逐文件用 git show HEAD:<path> 的基线内容复核，14 项完全相同，本次新增为 0。它们位于 tool_guard、上传服务与部分旧测试/工具中，未混入本功能修复。CI 的全仓 lint 作业可能因此仍失败，不将本次局部检查表述为全仓 CI 全绿。

Python 检查使用独立 Python 3.11 环境及 requirements.txt 的原有锁定依赖；Windows asyncio 需要回环套接字，测试在获授权的非沙箱进程运行。依赖包和浏览器产物均不提交。

## 复验命令

```powershell
python -m pytest -q tests/test_practice_schema.py tests/test_practice_store.py tests/test_practice_generator.py tests/test_practice_contracts.py tests/test_chat_practice.py
python tools/verify_practice_model.py --schema-only
node --test frontend/tests/practice.test.mjs
cd frontend
npx tsc --noEmit
```

可选浏览器检查，在项目根目录执行：

```powershell
npm install --prefix .scratch/practice-ui-deps --no-save esbuild playwright
$env:PRACTICE_BROWSER_EXECUTABLE = 'C:/Program Files/Google/Chrome/Application/chrome.exe'
node tools/verify_practice_ui.cjs
```

真实网关出题/评阅、真实向量库写入尚未验收；本次没有读取或使用服务器私钥，没有访问或更改服务器，没有部署。python tools/verify_practice_model.py 会显式调用配置的模型，可能计费，不在普通测试里执行。

## 2026-12-02 补充：公共校验与题型分流 PR

用户将未完成部分交给代理补齐，并要求三种题型的公共规则只检查一次，特殊规则按题型分流。本次先在 65b6957 上实现，再变基至最新 main f0c2d4c；按最新指示只提交 PR，不直接更新 main。保留并行提交对自动出题路由的关闭及页面按钮移除，不恢复入口或修改模型配置。

- practice_workshop/exercises.py：补齐 validate_question、grade_rule、same_submission。公共入口统一检查题号、题干、题型、字段类型和非空文本，再按 kind 调用唯一的专属函数。合法题目返回副本，不改输入；判分和幂等语义遵守原文档。
- core/practice_schema.py：保留既有 Pydantic 公共字段校验，再分派至填空、单选或简答的独立特殊校验。字段 schema、公开响应与接口路径没有变更。
- 变基前测试：234 项相关 pytest 回归通过（包含新增 9 项分流约定检查）；原 23 项标准库 unittest 验收通过。变基后的复验结果在下方记录。
- 变基至 f0c2d4c 后重新验证：234 项相关 pytest、23 项原验收、全仓 `ruff check .` 和两组离线模型契约检查全部通过。最新 main 的并行提交已修复前文记录的 14 项旧 lint 问题。
- CI：新增分流约定测试和独立函数验收；不新增生产依赖，不改模型适配、持久化或界面行为。

以上为本次实际复验。前文 131 项 CI 离线子集、浏览器及生产构建属于初版验收记录，本次没有改动对应前端代码，也未重复这些检查。
