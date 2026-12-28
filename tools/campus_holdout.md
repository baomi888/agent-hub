# 校园检索留出评测（第20轮）

- 五所高校七份官方网页或 PDF 的独立事实摘要，15 题（单来源 7、跨来源 5、无答案 3），URL、证据标签、问题固定在 `campus_holdout_cases.json`。
- 与原公开回归集的来源 URL 和问题不重叠。摘要为开发者整理而非原文；PDF 的事实摘要用 TXT 解析，其他材料以 Markdown 解析，尚未测原始 PDF/OCR。
- 不用留出集调节排序参数；后续算法迭代使用回归集，并在新的第三方题集确认泛化。此处不是第三方独立盲测。
- 第20轮本地基线（K=3、离线确定性 n-gram 向量）：14/17 证据，召回率 82.35%，10/12 有答案问题证据完整，MRR 0.9167，无答案 3/3 判弱或无依据。12/12 有答案问题也被判 weak，不能据此证明闸门准确或真实语义召回率。
- CI 离线烟测门槛为 0.80，基于上述基线取整；无答案题要求全部判弱或无依据。报告判定不等于生成答案正确。
- 已预留真实向量入口，需要配置本项目的向量服务；本轮未运行真实服务。

运行命令：

```bash
python tools/eval_retrieval.py --fake --campus-dataset tools/campus_holdout_cases.json --k 3 --min-evidence-recall 0.80
python tools/eval_retrieval.py --real --campus-dataset tools/campus_holdout_cases.json --k 3 --json holdout-real.json
```
