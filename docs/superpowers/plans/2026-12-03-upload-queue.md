# 第二轮上传队列实施计划

**目标：** 缩短空闲 worker 的领取等待，避免慢任务提前占用后续上传。

**架构：** 复用现有 worker 和 SQLite 原子领取，内部短轮询只扫描上传；通用调度逐项领取。保留已有分钟补扫、失败重试和并发配置。

## 任务

- [x] 在 `tests/test_upload_queue.py` 先写慢主题/领取隔离、过滤、并发唯一执行、失败恢复、扫描开关与分钟回退测试，运行观察失败。
- [x] `worker/scheduler.py` 扩展 `run_pending(limit, job_keys)`，改为逐项领取；增加 `_poll_uploads` 和内存 job store 内的间隔任务。`core/config.py` 与 `.env.example` 增加默认 2 秒、0 关闭的参数。
- [x] 运行新测试及原调度、上传、主题、配额相关回归；把新测试接入已有上传 CI 步骤。
- [x] 添加 `tools/benchmark_upload_queue.py`，使用实际调度 trigger 输出分钟扫描与短扫描的等待分布及适用边界。
- [x] 代码复核，验证开关不留下持久化扫描，核对重试与线程池上限未改。
- [ ] 创建 issue、提交独立后续 PR，报告本轮改动、基准结果和第一轮现有 CI 结论。

## 用户追加：修复 CI 阻塞

- [x] 恢复 `core/kb_images.py` 的实际实现及权限/路径/图片处理回归，修复原应用导入失败。
- [x] 清理既有 Ruff 10 项错误；本地完整跑 CI 的离线与脚本集合，不屏蔽测试。
- [ ] 将 CI 恢复独立提交回 PR #43，跟进新提交的 Python 3.11/3.12、Ruff、前端 CI 至终态。

## 本地验证记录

- 原 CI 离线集合 150 passed；练习 HTTP/持久化/模型集合 82 passed，模型 schema 检查通过；脚本式自测全部通过；Dashboard 真进程 E2E 34/34，通过临时库对账。
- 图片/导图/练习意图/调度全量回归 109 passed、25 subtests passed、1 skipped。跳过项是 Windows 无创建真实文件 symlink 权限；另有实际 junction 和可执行 symlink 标记拒绝测试覆盖边界。
- 新上传 CI 组合（上传、阶段、配额、队列、图片）66 passed、1 skipped；全仓 Ruff 通过。第二轮队列自身 9 项，含真实 1 秒测试间隔执行及禁用后重启验证。
- 空闲触发器模拟 600 个均匀到达时点：分钟扫描 P50=30.000s、P95=56.950s；默认 2 秒扫描本次 P50=1.018s、P95=1.868s、最大=1.968s。相位随启动时刻变化，结果不包含线程池/库锁/解析/模型，也不是线上端到端 P95。
- CI 恢复已作为独立提交 `b4c5eda` 补回 PR #43；后续队列 PR 以修复后的第一轮分支为基线。CI 增加 codex 基线分支的后续 PR 覆盖，保证后续差异也能自动验证。
- main 随后并发更新，已同步至 `9a7da22`，保留文件列表刷新、删库预检和友好异常；上传回调统一使用真实阶段。合并验证 95 passed、25 subtests passed、1 skipped，前端 14 项测试、TypeScript、全仓 Ruff 与生产构建通过。PR #43 最新验证运行：https://github.com/baomi888/agent-hub/actions/runs/47120163115 。
