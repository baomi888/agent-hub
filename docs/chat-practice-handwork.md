# 对话练习：原手写部分的完成实现

先读 [接口文档](chat-practice-api.md) 第 3、5、6 节。2026-12-02 用户将未完成部分交给代理补齐，完整实现位于当前工作区的 [exercises.py](../practice_workshop/exercises.py)，不依赖模型、数据库或第三方包，也不被生产主流程导入。原 `C:/biancheng/agent-hub` 工作区中的初稿保留；后续以本分支文件为准。

下面三个函数现已完成，可按顺序阅读，对照对应业务规则。SQLite、鉴权、SSE、模型 SDK 和 React 状态仍由主流程模块负责。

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

实现结构固定为 `_validate_common_question` 检查公共字段一次，然后通过 `_QUESTION_VALIDATORS[kind]` 调用唯一的题型校验函数。生产契约采用相同分层：Pydantic 公共字段校验后，只运行一个题型专属分支。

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

这是专门检验三个已完成函数的命令，23 项验收应全部通过。不需要服务器、密钥、pytest 或数据库。

请在当前工作区或检出本分支后运行命令。`practice_workshop/acceptance.py` 是原有 23 项验收（部分含多个边界输入），新增 `tests/test_practice_workshop.py` 检查公共校验只调用一次、特殊规则只进入对应分支以及公共失败时不进入分支。生产实现位于 core/practice_schema.py 和 core/practice_store.py，可用于对照。

## 5. 后续对照

阅读时重点对照：填空的大小写开关、单选的精确 ID、简答返回 None、幂等比较保留原始答案。此处的纯函数不代替主流程的短事务、归属校验和并发保护。
