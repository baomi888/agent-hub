# Agent Hub 技术对照实验

本目录归档 2026-12-09 的实验报告与原始结果。历史对照的试验代码和测试脚本见[复现补丁](reproduction.patch)。在实验基线的独立检出中，可先运行 `git apply --check <补丁路径>`，通过后应用补丁并按第 6 节运行。
论文数据和模型权重见文中的作者来源。基线 `1fb06b4` 比公开提交 [`774c448`](https://github.com/baomi888/agent-hub/commit/774c44858f055e75ed6cb8ec065ef9cb80ed1e31) 仅多一份论坛设计文档，二者的实验代码相同。

实验以本地工作区 `fix/sidebar-rail-trim-bottom` 的 `1fb06b4` 为基线，覆盖检索、上下文和工具编排。在 Python 3.12.16 下运行，使用项目的 LangChain 1.4.1、LangGraph 1.2.11 和 Chroma 0.5.23。框架对照额外使用独立安装的 OpenAI Agents SDK 0.26.2。每题的回答、引用、工具轨迹、耗时、公开数据及模型的 SHA-256 都在[原始结果](results.json)。论文的原始结果和每篇研究的适用条件见[13 篇论文研读](../调研_2026-12-09_Agent-Hub前沿论文.md)。

## 1. Agent Hub 实际工具路径

使用项目自己的 `build_agent → kb_search → RagPipeline → Chroma`，保留生产工具包装、资料边界和依据强度判断。八道中文校园题使用临时 Chroma 库里的固定文档及人工向量，来源、日期、编号、同义改写和失效草稿都有测试。每题四组跑相同的固定模型策略：调用一次知识库工具，读取工具返回的答案字段。正确要求答案和引用来源同时匹配。

| 策略 | 正确来源进入工具结果 | 正确证据可见 | 答案与引用都正确 |
| --- | ---: | ---: | ---: |
| 原实现，向量首条与原文前缀 | 4/8 | 3/8 | 3/8 |
| 单条开启 BM25 + RRF | 5/8 | 3/8 | 3/8 |
| 120 字符按问题选摘录 | 4/8 | 3/8 | 3/8 |
| 同时开启 | 5/8 | 4/8 | 4/8 |

| 问题 | 原实现 | 仅 RRF | 仅摘录 | 同时开启 |
| --- | --- | --- | --- | --- |
| NET-510 开通渠道 | 资料不足 | 校园门户 | 资料不足 | 校园门户 |
| 奖学金申诉期限 | 资料不足 | 资料不足 | 五个工作日 | 五个工作日 |
| MATH-205 重修申请 | 资料不足 | 资料不足 | 资料不足 | 教务平台 |
| BIO-304 归还时间 | 16点 | 15点（旧草稿） | 16点 | 15点（旧草稿） |
| 图书续借还能延长多久 | 14天 | 14天 | 资料不足 | 资料不足 |

PHY-271 和 CHEM-208 的两个候选在两个通道顺序恰好相反，等权 RRF 同分，保留向量赢家后两题都漏答。融合增加了拿到正确来源的机会。词面摘录能救回文本后段的事实，也会把含问题原词的帮助段落放在同义表达的正确答案之前。八道题的人工向量与固定模型用于定位因果链，测不到真实生产模型的回答准确率或首字延迟。

## 2. 公开数据上的检索和摘录消融

用 SciFact 作者发布的 5,183 篇摘要和 dev 的 300 条断言，其中 188 条有证据标注。真实向量用 all-MiniLM-L6-v2 的 AVX2 INT8 ONNX，最大 256 token、均值池化、单位归一化，精确搜索后换算到 Agent Hub 的平方 L2 距离。稀疏通道和 RRF 使用仓库实现，关键词候选固定 20 条，融合常数 60。另一组使用固定维度词特征的余弦检索作为便宜的词面控制。论文的 TREC、BEIR 整套榜单以及线上嵌入模型属于不同实验设置。 [SciFact 作者数据](https://github.com/allenai/scifact#dataset) · [MiniLM 模型](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) · [RRF 原论文](https://cormack.uwaterloo.ca/cormack/cormacksigir09-rrf.pdf)

| 向量通道 | 向量首条 | BM25 首条 | RRF 深度 12 | RRF 深度 20 | RRF 深度 40 |
| --- | ---: | ---: | ---: | ---: | ---: |
| MiniLM | 118/188 | 135/188 | 127/188 | 128/188 | 128/188 |
| 词面控制 | 95/188 | 135/188 | 101/188 | 100/188 | 99/188 |

在 MiniLM 组中，RRF 深度 12 比向量首条救回 16 个断言、弄错 7 个，首条命中率由 62.8% 增到 67.6%，BM25 单通道是 71.8%。候选深度从 12 加到 40，向量候选至少包含一个相关文档的断言从 174/188 增至 183/188，最终首条只多命中 1 题。

固定相同编码器和语料后，向量候选扩深可以提高候选覆盖。只给 Agent 一条资料时，更多候选不一定提高首条命中。独立核对候选、展示证据和回答三个环节对应 BrowseComp-Plus 的评测思想。候选深度 12、20、40 的消融沿用 Pi-Serini 的测量思路。两篇原论文的工具和语料范围更广。 [BrowseComp-Plus](https://aclanthology.org/2026.acl-long.1023/) · [Pi-Serini §6](https://arxiv.org/html/2605.10848)

摘录用标注的正确文档来冻结检索。209 个断言与证据文档配对中，162 个配对的所有标注句都超过 120 字符，剩余 47 个配对至少有一条能放入预算的标注句。前缀保留了 3/47，问题相关摘录保留了 5/47，其中救回 3 个、弄丢 1 个。指标只要求完整显示任一标注句，多句联合证据仍可能不足。

## 3. 真实模型的长上下文位置实验

从 Lost in the Middle 作者发布的键值数据取前四条，使用相同干扰项，把正确键值放在开头、中间、末尾。另跑只给正确键值的 oracle。用 llama.cpp b13077 在 CPU 上运行 SmolLM2-135M-Instruct Q4_K_M，温度 0，提取输出里的首个完整 UUID 判分。 [原论文](https://aclanthology.org/2024.tacl-1.9/) · [作者数据](https://github.com/nelson-liu/lost-in-the-middle/tree/main/kv_retrieval_data) · [模型权重](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF) · [llama.cpp 版本](https://github.com/ggml-org/llama.cpp/releases/tag/b13077)

| 每个多记录提示的键值数 | Oracle | 开头 | 中间 | 末尾 |
| --- | ---: | ---: | ---: | ---: |
| 5 | 2/4 | 0/4 | 0/4 | 0/4 |
| 20 | 2/4 | 0/4 | 0/4 | 0/4 |

真实生成的失败有两类。一些回应复制了问题里的键，一些回应生成了输入里不存在的内容。模型在 oracle 也只有 2/4，这个实验无法分辨位置效应，暂不足以启用生产提示重排。

## 4. 工具编排与框架对照

同一份提醒任务、内存工具状态与脚本模型策略，分别运行 LangGraph、OpenAI Agents SDK 和纯 Python 循环。任务需要先读截止日期，再写入一次提醒，评分同时检查答复与最终状态。四次固定试验有两次模拟读取临时故障。课程不存在时，即使遇到一次临时故障，三种实现都能在重试后停止，最终没有写入。 [ReAct 原论文](https://arxiv.org/abs/2210.03629) · [τ-bench 原论文](https://arxiv.org/abs/2406.12045)

| 实际执行路径 | 无重试，完成数 | 只读失败重试一次，完成数 | 本机样例中位耗时 |
| --- | ---: | ---: | ---: |
| LangGraph | 2/4 | 4/4 | 8.07 ms |
| OpenAI Agents SDK | 2/4 | 4/4 | 9.97 ms |
| 纯 Python 循环 | 2/4 | 4/4 | 小于 0.01 ms |

三条路径的 `pass^2` 都从 1/6 增至 1，`pass^4` 从 0 增至 1。正常试验花 3 次模型调用，恢复试验花 4 次。分数来自固定故障和固定策略。计时包含构造及部分首次初始化，纯 Python 路径直接执行夹具策略，只有两套真实框架执行各自的消息转换及工具调度。框架迁移仍需另外验证生产流式事件、审批恢复、权限注入、工具预算、历史和配额。

## 5. Agent Hub 架构核对

| 当前链路 | 有价值的技术方向 | 这轮验证结果 |
| --- | --- | --- |
| [路由](../../core/router.py)与 [SSE](../../api/chat.py) | 可校准的按需检索，先衡量可省掉的预检索、漏触发率和首字延迟 | 现有路径已有模型分流、规则门槛、预取和失败兜底。实验固定走知识库，路由收益尚待实测 |
| [检索与索引](../../kb/rag_core.py)、[导入队列](../../service/kb_upload.py) | 固定语料对照候选深度、稀疏检索和重排，再衡量索引成本 | 已对照真实 MiniLM、BM25、RRF。ColBERTv2 或重排模型的收益需要独立的中文标注集和延迟数据 |
| [历史压缩](../../core/context_compress.py)与[工具观察](../../agent/tools.py) | 区分会话摘要和本轮证据选择，分别测保真、长度和回答 | 已在工具路径对照 120 字符摘录。论文位置效应、长期历史压缩和生产模型收益仍需各自实验 |
| [工具守卫](../../core/tool_guard.py)与[混合编排](../../hybrid/orchestrator.py) | 显式工作流、可恢复的只读步骤和带最终状态的评测 | 三套执行路径的固定故障对照支持有限只读重试。还需在真实工具上确定错误分类及写入幂等语义 |
| 实验基线的运行缓冲与[Agent 构建](../../agent/builder.py) | 把跨进程运行恢复和会话历史分别建模，在运行边界比较框架 | LangGraph 保留底座。快速框架对照仅覆盖同一次运行，跨进程恢复与 SSE 重连协议需要独立对照 |

OpenAI Agents SDK 已验证基本工具执行和末态一致性。Pydantic AI 的类型约束适合评估结构化输出与工具参数，持久执行需要配套运行器。LlamaIndex Workflows 的事件模型适合在独立文档流程做适配试验。Deep Agents 的文件上下文和委派面向长时任务，校园问答仍需要先证实这类额外步骤的价值。这三个候选查阅了官方文档。 [OpenAI Agents SDK 测试机制](https://openai.github.io/openai-agents-python/testing/) · [Pydantic AI 持久执行](https://pydantic.dev/docs/ai/capabilities/durable_execution/overview/) · [LlamaIndex Workflows](https://developers.llamaindex.ai/python/llamaagents/workflows/) · [Deep Agents](https://docs.langchain.com/oss/python/deepagents/overview)

## 6. 应用改动及复跑

两个候选都接到真实入口并默认关闭，可在测试环境独立开启。开关由启动时环境读取。

- `HYBRID_SINGLE_RESULT_ENABLED=1` 让 `top_k=1` 走现有 RRF 融合路径，要求 `HYBRID_ENABLED=1`、候选倍率大于 1、库未超过关键词索引上限。关键词不可用或没有词面命中时回到向量首条。
- `KB_QUERY_EXCERPT_ENABLED=1` 让 Agent 的 `kb_search` 在同一份已检索文本中按问题选连续摘录，仍有 120 字符上限。资料边界和来源页码由现有逻辑输出。

用项目依赖环境的 Python 执行，推荐 3.12。隔离入口会为 SQLite 和 Chroma 建临时路径。

```powershell
python tools/run_isolated_tests.py -q -s tests/test_agent -k 'not openai'
```

OpenAI SDK 单独装入测试目录，在另一个 PowerShell 里用 `PYTHONPATH` 加载，只运行框架对照中的 OpenAI 用例。实测把这套依赖覆盖到整个 Agent Hub 测试进程，会让 Chroma 透过其 OpenTelemetry 依赖遇到导入错误。Windows 运行 SDK 用例时，`asyncio` 需要能初始化本机回环套接字。隔离入口禁止外网，SDK 跟踪关闭。

```powershell
python -m pip install --target .scratch/test-agent/sdk openai-agents==0.26.2
$env:PYTHONPATH = (Resolve-Path .scratch/test-agent/sdk).Path
python tools/run_isolated_tests.py -q -s tests/test_agent/test_workflow_backends.py -k openai
```

公开语料和模型较大，保存在忽略目录 `.scratch/test-agent/`。用 SciFact 作者的 `data.tar.gz`、模型页的 `onnx/model_quint8_avx2.onnx` 和 `tokenizer.json` 复跑检索。去掉两个模型参数可复跑词面控制。位置实验用作者的 `kv-retrieval-75_keys.jsonl.gz` 及上面链接的 Q4_K_M 权重。把最后一条命令的 `--keys 20` 改为 `--keys 5` 可复跑短提示。

```powershell
python tools/run_isolated_tests.py --script tests/test_agent/scifact_eval.py .scratch/test-agent/scifact.tar.gz --model .scratch/test-agent/model.onnx --tokenizer .scratch/test-agent/tokenizer.json
python tools/run_isolated_tests.py --script tests/test_agent/lost_in_middle_eval.py .scratch/test-agent/lost-kv75.jsonl.gz --executable .scratch/test-agent/llama/llama-completion.exe --model .scratch/test-agent/smollm2-q4.gguf --keys 20
```
