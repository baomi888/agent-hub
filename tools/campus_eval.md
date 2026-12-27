# 校园检索离线回归

在仓库根目录、已安装 requirements.txt 的环境运行以下命令。

```sh
python -m tools.eval_campus
python -m tools.eval_campus --dataset tools/campus_public_cases.json --k 3
python -m pytest -q tests/test_kb_anchors.py tests/test_eval_campus.py
```

第一条命令输出 JSON。保留报告中的 sha256 和 k，只有题库、代码版本和检索深度相同的结果才适合复跑核对。延迟统计本地检索与排序，未计入索引构建、网络和回答生成。模型调用次数和费用均为零。

报告比较 BM25 原始排名、相同候选池上的 MMR、以及加入问题词覆盖奖励的 MMR。三个路径共享语料和标注；小样本只用于回归，不能证明真实语料中的准确率提升。

campus_cases.json 包含虚构材料。每道题依次标注题型、问题、全部必要来源和预期回答要点。来源名应唯一，历史版本分开命名。无答案题的必要来源为空，冲突题要列出双方来源。

- complete / with_evidence 表示有证据题中，前 k 条找齐全部必要来源的比例。找齐新旧文件也不能证明模型选对了版本。
- unanswerable_with_hits 单列无答案却召回候选的情况。检查 rows 中的 hits 与 expected，评估是否容易误答。
- missing 列出漏掉的必要来源。加入新案例后应同时复核相关旧题的标注。
- evidence_recall 为全部标注必要片段的微平均召回率；mrr 为每道有证据题首个必要片段排名倒数的平均值。无答案题不纳入这两项。

## 公开资料事实摘要评测

`campus_public_cases.json` 依据 2026-12-27 查阅的三所高校图书馆公开网页（河北师范大学、攀枝花学院、武汉科技大学），按事项拆成 9 个事实摘要片段，附官方来源 URL。包含单片段、跨片段、跨校和无答案共 16 题；不是网页全文，不测试 PDF 解析、线上向量检索、模型回答准确率或用户学校的政策。

首次运行结果（三种策略相同）：

| k | 找齐必要证据 | 必要片段召回率 | MRR | 无答案但有候选 |
|---|---:|---:|---:|---:|
| 1 | 8/13 | 72.2% | 1.00 | 3/3 |
| 2 | 11/13 | 88.9% | 1.00 | 3/3 |
| 3 | 13/13 | 100% | 1.00 | 3/3 |

该样本展示了对跨资料问题保留足够候选的重要性，也表明无答案时的词面命中不能当作答案依据。此处的 100% 是九个摘要上的已标注证据召回，不是实际部署准确率。更大的真实文件测试应由获得授权的资料和人工标注补充。

## BM25 排序性能微基准

只测预建内存索引上的查询，不计入索引构建、Chroma、网络或模型；同分排序与原评分公式有精确回归断言。

```python
import statistics
import time

from kb.rag_core import _BM25, _tokenize

texts = [f"校园图书借阅规定 学生借期 续借 {i % 23} 预约 {i % 137} 条款" for i in range(12000)]
index = _BM25([_tokenize(t) for t in texts])
query = "学生图书借阅期限续借预约 23"
index.top(query, 30)
times = []
for _ in range(35):
    start = time.perf_counter_ns()
    index.top(query, 30)
    times.append((time.perf_counter_ns() - start) / 1e6)
print(statistics.median(times))
```

本地 Python 3.11 单次对照，12,000 片段、Top 30、35 次查询的中位延迟由 19.609 ms 降为 8.586 ms（约 56% 降低）；非线上延迟承诺。优化只缓存文档长度归一化因子，并在大候选池使用有界堆筛选，原始 BM25 分数及同分顺序不变。小语料仍使用原排序。

## 新入库片段

新切片附带同页、同章内每侧最多 160 字符的原文。检索仍按子片段评分，选中后按需恢复上下文，所有命中合计最多增加 960 字符，每个扩展后片段不超过 1500 字符。旧索引没有附加上下文时保持原行为，不要求全量重建。

text_digest 是清洗后全文的 SHA-256，各页 UTF-8 字节长度以 8 字节大端序写入摘要后再写入页内容。它用于识别文本变化，不作为跨库文档身份或授权凭证。

char_start 和 char_end 是从零开始、左闭右开的 Unicode 字符区间。PDF 使用页内位置，其他格式使用解析文本位置。Markdown 的 section_path 仅识别围栏代码块之外的井号标题。展开聊天引用可查看章节和从 1 开始的字符范围。旧库未回填时仍沿用原有引用展示。

