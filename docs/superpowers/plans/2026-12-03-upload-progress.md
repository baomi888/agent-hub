# 第一轮上传优化实施计划

**目标：** 每个文件可见真实传输进度与后台阶段，入库成功不等待主题补抽，可重试失败保持处理中。

**已确认设计：** 2026-12-03 用户确认 P0 范围及独立工作区实施。保留现有库锁和 embedding 并发，不声称未经实测的性能提升。

**架构：** 浏览器逐文件提交，按受控顺序发送并独立追踪后台任务；XHR 提供真实传输字节进度。后台复用持久化上传任务表，增加阶段、阶段耗时与主题补抽状态；主题走独立 scheduler job。旧任务、旧数据库和现有多文件 API 保持兼容。

**技术：** Next.js/React、TypeScript、FastAPI、SQLite、APScheduler。

## 后端任务

- [x] 在 tests/test_kb_upload_async.py 增加阶段、耗时、可重试/终态、主题解耦回归，运行并观察失败。
- [x] service/kb_upload.py 安全迁移旧表，返回 stage、stage_timings_ms、next_attempt_at；记录 queued、waiting_lock、parsing、indexing、registering、done 阶段。后台阶段不伪造百分比。
- [x] 新增 service/kb_topics.py 独立持久化主题任务，core/scheduler.py 注册定义，worker/scheduler.py 挂载 handler。入库成功后不等待主题模型；主题失败可独立重试，不回退上传成功。
- [x] 覆盖归属隔离、旧表迁移、等待主题时上传已成功、重试恢复和最终失败。

## 前端任务

- [x] 先写可重复运行的传输/轮询/多文件失败隔离测试，并观察缺功能导致的失败。
- [x] lib/api.ts 用 XHR 提供上传字节回调，pollUploadJob 首次立即查询并逐次发布后台状态。
- [x] 新增共享文件进度控制及列表组件。每项显示文件名、进度条、小字阶段；传输完成但未收到 202 显示正在接收；后台用不定进度，完成才显示已入库。
- [x] 接入资料库页面与工作台；单个文件失败保留其他文件结果；超时/断网提示状态待确认，后台已接收的任务不得触发删库回滚。
- [x] 兼容逐文件请求：累计实际字节扣上传额度，显式请求限流按 retry_after 有限重试。

## 验证与发布

- [x] 运行上传、scheduler、主题相关 pytest；运行 Ruff、TypeScript、ESLint、前端构建。
- [x] 浏览器用隔离测试数据验证多文件进度、阶段变化、部分失败和两个入口。
- [x] 规格复核及代码复核，修复确认的问题。
- [x] 创建 [issue #42](https://github.com/baomi888/agent-hub/issues/42)、推送 codex/upload-progress 分支、创建 [PR #43](https://github.com/baomi888/agent-hub/pull/43)；报告实际优化和验证限制，不合并或部署。

## 验证记录

- 相关后端回归 63 passed、20 subtests passed；另测并发/限流/向量守卫 25 passed；上传落盘脚本通过。
- 前端上传回归 8 passed，TypeScript、改动文件 ESLint 与 Ruff 通过；两个入口的浏览器 fixture 测试通过，含移动端无横向溢出。
- 生产构建采用 `next build --webpack`，从内容一致的无单引号路径运行。Windows 工作区路径中的单引号使 Next metadata loader 生成无效字符串；默认 Turbopack 还遇到子进程通信错误。
- 当前 main 缺少 `api/chat.py` 引用的 `core/kb_images.py`，7 项 scheduler API 用例无法初始化，单独排除；全仓 Ruff 有 10 项既有错误，均在本次未修改的文件中。本次改动未修复这些无关问题。
- 真实模型、线上检索可见性和耗时分位数未实测。
