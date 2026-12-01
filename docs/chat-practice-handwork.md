# 对话练习：你要手写的部分

先读 [接口文档](chat-practice-api.md) 第 3、5、6 节。完整主流程由代理负责实现；用户已要求本次不处理个人练习，因此下述内容仅保留为学习分工参照。原本地工作区 `C:/biancheng/agent-hub/practice_workshop/exercises.py` 保持原样，不在此次提交范围内，也不会被主流程导入。

建议只手写下面三个函数，按顺序完成。它们覆盖真实业务规则，暂不要求你处理 SQLite、鉴权、SSE、模型 SDK 和 React 状态。

## 1. validate_question(question: dict) -> dict

对应接口文档 §3.1。输入为**服务端草案题目**，不是带 `rule/attempts` 的前端公开题卡。字段同 `core/practice_schema.py` 中的 PracticeQuestion：

```python
{
    "question_id": "q1",
    "kind": "fill_blank",
    "prompt": "json.___ 用来解析字符串",
    "options": [],
    "answers": ["loads"],
    "case_sensitive": True,
    "rubric": "",
    "example_answer": "json.loads(text)",
}
```

合法则返回原 dict 的一份副本，不修改传入对象；不合法抛 ValueError。你只负责业务规则，Pydantic 的完整类型/长度校验由主流程负责。

练习的合法草案输入约定为已完成类型检查和字符串首尾空白规范化；你不用重新实现 Pydantic。全空白的 ID、题干、选项和规则答案作为非法边界仍要拒绝。学生传入的作答原文另行处理，不在这里规范化保存。

要求：必需的 question_id/prompt 非空；只支持三种 kind。填空题恰好一个 `___`、至少一个非空答案且无选项；单选 2–6 个非空唯一选项 ID、选项文本非空、恰好一个答案且属于选项 ID；简答 rubric/example_answer 非空且不带 options/answers。

建议先写三种正常输入，再写错题测试。不要调用模型，也不要执行题目中的代码。

## 2. grade_rule(question: dict, answer: str) -> bool | None

对应接口文档 §3.1、§5。输入还是草案题目，先调用你写的 validate_question。合法规则题返回 True/False；简答返回 None，不能用 False 代替。

两端空白不参与判分；中间空白保留。填空按 case_sensitive 开关决定大小写是否敏感；单选按选项 ID 精确匹配，不能忽略大小写，不能比较选项文字。

例：答案 loads、输入 ` loads ` → True；大小写敏感时 `Loads` → False；case_sensitive=False 时 `Loads` → True。

## 3. same_submission(saved: dict, submitted: dict) -> bool

对应接口文档 §5。假定两条记录已定位到同一个当前用户/会话/artifact，你只比较这四项：`attempt_id/question_id/revision/answer`。

四项都存在且完全相等返回 True；缺字段或任何一项不同返回 False。答案比较原始文本，不 trim；`loads` 和 ` loads ` 是不同提交内容。忽略 saved 的 correct/review_status 等服务器附加字段。

此函数不写数据库；生产仓储仍必须在短事务里完成“查重 + 插入”，纯函数本身不能保证并发幂等。

## 4. 怎么开始与验收

在项目根目录打开 PowerShell：

```powershell
python -m unittest practice_workshop.acceptance -v
```

这是专门检验待填函数的命令。未填写时出现 NotImplementedError 是预期；逐项填写后，直到全部通过。不需要服务器、密钥、pytest 或数据库。

将来练习时，在上述原工作区只编辑 `practice_workshop/exercises.py`；`practice_workshop/acceptance.py` 是验收题目（23 项测试，部分含多个边界输入）。这些文件不随本次主流程提交。完整主流程对应实现位于 core/practice_schema.py 和 core/practice_store.py，可用于完成练习后的对照。

## 5. 做完后向我交接

告诉我“练习写完了，检查一下”，我会核对你写的函数与接口文档、运行这组测试，再讲解边界。你当前无需改服务器、.env、数据库或生产路由。
