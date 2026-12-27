# 校园检索离线回归

在仓库根目录、已安装 requirements.txt 的环境运行以下命令。

```sh
python -m tools.eval_campus
python -m pytest -q tests/test_kb_anchors.py
```

第一条命令输出 JSON。保留报告中的 sha256 和 k，只有题库、代码版本和检索深度相同的结果才适合复跑核对。延迟仅统计本地 BM25 查询，未计入索引构建、网络和回答生成。模型调用次数和费用均为零。

campus_cases.json 包含虚构材料。每道题依次标注题型、问题、全部必要来源和预期回答要点。来源名应唯一，历史版本分开命名。无答案题的必要来源为空，冲突题要列出双方来源。

- complete / with_evidence 表示有证据题中，前 k 条找齐全部必要来源的比例。找齐新旧文件也不能证明模型选对了版本。
- unanswerable_with_hits 单列无答案却召回候选的情况。检查 rows 中的 hits 与 expected，评估是否容易误答。
- missing 列出漏掉的必要来源。加入新案例后应同时复核相关旧题的标注。

## 新入库片段

text_digest 是清洗后全文的 SHA-256，各页 UTF-8 字节长度以 8 字节大端序写入摘要后再写入页内容。它用于识别文本变化，不作为跨库文档身份或授权凭证。

char_start 和 char_end 是从零开始、左闭右开的 Unicode 字符区间。PDF 使用页内位置，其他格式使用解析文本位置。Markdown 的 section_path 仅识别围栏代码块之外的井号标题。展开聊天引用可查看章节和从 1 开始的字符范围。旧库未回填时仍沿用原有引用展示。

