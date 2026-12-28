# 证据充分性回归与真实验收

本轮不调整召回排序和相似度阈值。高相似度与证据条件覆盖分别记录，
显式条件缺失时降级示弱而保留候选；通过规则检查并不表示已经验证事实蕴含。

## 离线验证

- 公共及原留出题集共 31 题：给标注证据或无答案题全量候选人为赋予高相似度，
  25 道有答案题仍为强相似且未触发降级，6 道无答案题均触发示弱。
  此测试不是盲测、真实向量检索或 LLM 回答正确率。
- 假向量完整检索：公开集证据 18/18，原留出集 14/17；
  跨来源证据召回分别为 100% 和 70%，无答案题 6/6 示弱。
  假向量的有答案题相似度普遍偏低，不能据此校准真实模型。

## 真实向量复测

在配置好原 Embedding 模型与 API 的环境中执行：

```bash
python tools/eval_retrieval.py --real --campus-dataset tools/campus_public_cases.json --k 3 --min-evidence-recall 1 --min-multi-source-recall 1 --min-answerable-strong-rate 0.90 --json public-real.json
python tools/eval_retrieval.py --real --campus-dataset tools/campus_holdout_cases.json --k 3 --min-evidence-recall 1 --min-multi-source-recall 1 --min-answerable-strong-rate 0.90 --json holdout-real.json
```

门槛：保持原测试 100% 证据召回，6 道无答案题全部示弱，有答案题强依据率至少 90%。
核查 `incomplete_strong`、`evidence_issues` 和原文，不能用强依据率代替答案准确率。
本轮参考了这两套已公开的题集，原留出集不再是独立盲测；
上线前还应使用新题、原始文档、OCR 和最终生成答案做独立验收。
