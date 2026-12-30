"""Vendor-neutral practice generation use case."""

from __future__ import annotations

import asyncio
import re
from typing import Protocol

from core.practice_evidence import check_original_answers
from core.practice_schema import PracticeDraft, validate_draft


class PracticeGenerator(Protocol):
    @property
    def model(self) -> str: ...

    async def generate(self, question: str, source_snapshot: str) -> PracticeDraft: ...


class PracticeRepository(Protocol):
    def freeze(
        self, owner: str, sid: str, message_id: int, draft: PracticeDraft, source_snapshot: str, model: str
    ) -> dict: ...


# 2026-12-03 修：原正则"给我|出"后面**必须先接数量词**，于是
#   "给我出几道练习题"（给我 + 出 + 几道）匹配不上 → 练习卡永远不触发。
#   实测这些常见说法全落在缝里：给我出几道练习题 / 帮我出几道题 /
#   来几道练习题 / 我想做题。
# 现在把"请求动作"和"数量+量词+题名"拆成两段，中间允许再插一个动作词，
# 顺序也放宽（先数量后动作、先动作后数量都收）。
#
# ★ 2026-12-04 再修（用户要求「按我的描述出题」）：
#   上一版仍是"动作词 + 紧邻数量/题型"。但真实说法中间会夹章节和知识点：
#     "给我出第三章的填空题"            ← 夹了"第三章的"
#     "帮我出几道 Python 面向对象的判断题"  ← 夹了学科+章节
#     "出 5 道关于列表和字典的选择题"      ← 夹了"关于…"
#     "根据资料给我出理解题"            ← 中间是"资料"
#   这些全都匹配不上，等于"按描述出题"这条需求根本没接上。
#   现在允许动作词与题型之间**隔着最多 20 个非标点字符**（章节/学科/知识点），
#   只要最后落到一个题型词就认。
_TYPES = (
    r"(?:练习题|练习|题目|试题|单选题|多选题|填空题|填空题|选择题|简答题|判断题"
    r"|辨析题|理解题|应用题|编程题|计算题|题)"
)
# 中间那段：不含换行的任意描述（"第三章的"、"Python 面向对象的"、"关于列表和字典的"）。
# ★ 2026-12-04 再修：上一版把标点也排除了，于是用户真实说法
#     "帮我出几道Python的面对对象编程的有关。单选题。"
#   中间有个句号就断了，触发不了（用户截图实测）。
#   现在只排除换行，标点也算描述的一部分；但仍然卡 0-20 字，
#   避免把 "帮我出…" 和隔了半句话才出现的"题"字误连。
_GAP = r"[^\n]{0,20}"
# ★★ 2026-12-04 用户明确要求：「无论说什么，只要沾了出题的就触发」。
# 原做法要求「动作词 + 描述 + 题型」连成一条链，太脆 —— 用户多打一个句号
#     "帮我出几道Python的面对对象编程的有关。单选题。"
# 整条就落空（同一晚因为数量词、章节名、标点各踩一次）。
# 改成**关键词组合**：句子里同时出现【出题意图】和【题目名词】就算，
# 中间隔着什么、什么顺序都不管。
_HAS_INTENT = re.compile(
    r"出题|出几道|出一些|出点|出一道|出几题|出\s*\d+\s*道"
    r"|出[一二三四五六七八九十]|来几道|来点题|来几题|来一道"
    r"|帮我出|给我出|帮忙出|给我来|帮我弄|考考|考一下"
    r"|测验|测试一下|练习一下|做几道|做点题|做题|刷题|想要|需要|来点|搞点|整点|再来一组|再来一组同类|换一组|下一组|再出一组"
)
_HAS_NOUN = re.compile(r"题|练习|测验|测试|考卷|试卷")
# 单独出现就等于"给我出题"的短语（不需要再出现"题"字）
_STANDALONE_INTENT = re.compile(
    r"再来一组|再来一组同类|换一组|下一组|再出一组|再来几道|再来点|再练一组"
    r"|下一批|换一批|继续出题|继续练习"
)


_REQUEST = re.compile(
    r"考考?我"
    # ★ 2026-12-16：动作词只保留明确的"生成/出"类；"给我|帮我|帮忙"必须**紧跟数量词**
    #   才算（"给我几道练习题"），否则 "帮我解答判断题"（帮我+解答判断+题）、
    #   "给我全部的题目和解析"（给我+全部的+题目）都会被误判成出题请求，线上真的
    #   错出了练习卡（见 tests/test_practice_intent.py 的回归用例）。
    r"|(?:出|生成|设计|来|做|整|准备|安排)" + _GAP +
    r"(?:[一二三四五六七八九十两\d]+(?:道|个|组))?" + _GAP + _TYPES
    +     r"|(?:给我|帮我|帮忙)" + _GAP +
    r"(?:[一二三四五六七八九十两几\d]+(?:道|个|组))" + _GAP + _TYPES
)
# 求解答/讲解既有题目的信号：出现这些词时，除非句子里还有明确的"生成新题"动作，
# 否则不走出题流程。"解析"也出现在"解析几何"里，所以有"出几道/出题"等显式动作时放行。
_ANSWER_INTENT = re.compile(
    r"解答|解释|解析|详解|讲解|答案|作答|回答|分析|梳理|整理|列出|列举|汇总|总结"
    r"|批改|检查|订正|纠正|替换|改正|纠错|判断对错|对不对|为什么|怎么做|怎么算"
    r"|是什么|什么意思|含义|区别|讲讲|说说"
)
_EXPLICIT_GEN = re.compile(
    r"出题|再出|帮我出|给我出|帮忙出|出\s*\d+\s*道|出[一二三四五六七八九十两]"
    r"|出几道|出一些|出点|出一道|出几题|来几道|来点题|来几题|来一道"
    r"|再来一组|换一组|下一组|再练一组|生成[^。！？\n]{0,12}题|设计[^。！？\n]{0,12}题"
)
_NEGATIVE = re.compile(
    r"(?:不要|不用|不必|别|无需|不想|不能|不需要|先不|暂不|不是)[^，。！？；\n]{0,24}$|不(?:再|给我|帮我|让你)?$"
)


def detect_practice_intent(question: str) -> bool:
    """Route explicit requests only; knowledge discussion keeps ordinary chat."""
    if not isinstance(question, str):
        return False
    # Mentioning a quoted command is not itself an instruction.
    text = re.sub(r"[“「『\"][^”」』\"]*[”」』\"]", "", question)
    if re.search(r"(?:是什么意思|有什么意义|如何出题|怎么出题|出题(?:思路|方法|背景|意图|依据|原因|特点))", text):
        return False
    # ★ 2026-12-16：求解答/讲解的句子不是出题指令（"帮我解答判断题，要详细解释"、
    #   "给我全部的题目和解析"、"把答案替换之后给我全部的解析"）。只有句子里同时带
    #   明确的生成动作时才继续往下判（"帮我出5道解析题"仍应出题）。
    # ★ 2026-12-27：多题型混合表述常省略"题"字（"出名词解释、选择、填空、简答、
    #   论述各 20 道"）。按与 practice_plan 相同的口径先补齐题型后缀再判数量。
    typed = re.sub(r"(?<![多单])选择(?!题)(?=[、，和各0-9])", "选择题", text)
    typed = re.sub(r"(填空|单选|简答|论述|判断)(?!题)(?=[、，和各0-9])", r"\1题", typed)
    if (
        re.search(
            r"(?:出|生成)(?:名词解释|选择题|填空题|判断题|论述题|简答题)|生成试卷|来一套",
            typed,
        )
        and len(set(re.findall(r"选择题|单选题|填空题|判断题|名词解释|论述题|简答题", typed))) >= 2
    ):
        return True
    if _ANSWER_INTENT.search(text) and not _EXPLICIT_GEN.search(text):
        return False
    # ★ 2026-12-04：这些短语**本身就等于"给我出题"**，不带"题"字也要认。
    #   用户实测："再来一组"「换一组」这类追练说法说出口就该出题，
    #   而不是要求他必须带"练习题"三个字。
    if _STANDALONE_INTENT.search(text) and not _NEGATIVE.search(text):
        return True
    # 关键词组合：意图 + 名词同时出现即触发（用户要求"沾了出题就触发"）
    mi = _HAS_INTENT.search(text)
    if mi and _HAS_NOUN.search(text):
        # 只有前面紧跟否定词时才否决（"不要出题""别给我出题"）
        if not _NEGATIVE.search(text[: mi.start()]):
            return True
    # 退路：老的正则链，覆盖"来几道练习题"这类没写意图词的短句
    for match in _REQUEST.finditer(text):
        if not _NEGATIVE.search(text[: match.start()]):
            return True
    return False


def _attachment_source_text(attachments: list[dict] | None) -> str:
    """把历史附件从 uploads 目录重新抽成出题可用的文本。

    2026-12-21 修「发过的文件换一轮出题就不识别」。此前 messages 只存了文件名，
    正文从未落库；出题快照只读 content，于是历史里只剩「我发过文件」这句话。

    这里**不存正文**（会把消息表撑爆），而是凭已存的 path 现抽：
      · 同一条安全边界 `safe_chat_upload_path`，挡住目录穿越；
      · 只取抽出文字的文档。截图类附件出题模型读不了，硬塞只会稀释题目原文；
      · 抽取失败一律降级为空串，绝不让一份坏文件把整次出题打挂。
    """
    if not attachments:
        return ""
    try:
        from core import doc_extract

        result = doc_extract.extract_attachments(
            attachments, resolver=doc_extract.safe_chat_upload_path
        )
    except Exception:  # noqa: BLE001 - 附件是辅助来源，失败不能挡住出题
        return ""
    blocks: list[str] = []
    for fc in result.files:
        text = (fc.text or "").strip()
        if not text:
            continue
        note = "\n（该文件内容有截断，只看到前面部分）" if fc.truncated else ""
        blocks.append(f"【文件：{fc.filename}】\n{text}{note}\n【文件结束】")
    return "\n\n".join(blocks)


def _fit_material(text: str, budget: int) -> str:
    """按完整检索块裁剪，答案补充不得脱离原文档。"""
    if len(text) <= budget:
        return text
    # 文档正文可能含空行；只按检索块头切分，禁止截掉题干后独留答案。
    blocks = re.split(r"\n\n(?=【(?:材料|答案解析|网页)\d+】)", text)
    keep: list[int] = []
    total = 0
    groups: set[str] = set()
    for answers in (False, True):
        for i, block in enumerate(blocks):
            if i in keep or block.startswith("【答案解析") != answers:
                continue
            group = re.search(r"\[文档D(\d+)\]", block.split("\n", 1)[0])
            target = re.search(r"\[对应文档D(\d+)\]", block.split("\n", 1)[0])
            linked = target or group
            if answers and linked and linked[1] not in groups:
                continue
            if total + len(block) + 2 > budget:
                continue
            keep.append(i)
            total += len(block) + 2
            if not answers and group:
                groups.add(group[1])
                # Reserve the explicitly linked answer sheet before less
                # relevant primary blocks consume the remaining budget.
                for j, candidate in enumerate(blocks):
                    if j in keep or not candidate.startswith("【答案解析"):
                        continue
                    if f"[对应文档D{group[1]}]" not in candidate.split("\n", 1)[0]:
                        continue
                    if total + len(candidate) + 2 <= budget:
                        keep.append(j)
                        total += len(candidate) + 2
    if not keep:
        # 未结构化附件仍可按长度裁剪；结构化题库不可留下半道原题。
        return "" if text.startswith("【材料") else text[:budget]
    return "\n\n".join(blocks[i] for i in sorted(keep))


# 普通快照上限 16000，检索出题上限 32000（core/practice_store.freeze 硬校验，超出整次出题失败 ——
# 2026-12-27 线上实锤：答案邻近检索上线后材料块不截断 + 历史段把总量顶过线）。
# 材料段预算 12000 或 28000，历史按剩余空间收缩（历史只是避重参考，材料才是出题依据）。
_MATERIAL_BUDGET = 12000


def freeze_source_snapshot(
    history: list[dict],
    limit: int = 16000,
    extra_attachments: list[dict] | None = None,
    material: str = "",
    material_label: str = "",
) -> str:
    """Keep the nearest user/assistant text in chronological order, bounded in total.

    ★ 带文件的那条 user 消息：文件正文拼在 **content 前面**，并从头截取。
      题目几乎都写在文件开头，沿用普通长消息的"从尾部截取"会把题干整段丢掉。
      没有附件的消息保持原口径（保留最近的尾部结论），不动既有行为。

    ★ 2026-12-27 检索材料段：传了 material 时放在最前面并标注"出题依据"，
      历史段落降级为"仅供避重与变式参考"。此前用户指定「出另一章的题」时，
      上一章的历史把快照占满、新材料不在场，模型只能出旧章变式 —— 分节标注
      就是在纠正这个权重。
      不传 material 时返回值与旧版逐字节一致（既有测试依赖旧格式）。
    """
    if limit <= 0:
        return ""
    extra = _attachment_source_text(extra_attachments)
    entries = history + ([{"role": "user", "content": "【本轮上传的文件】\n" + extra}] if extra else [])
    # 带材料时先给材料留预算，历史按剩余空间收缩 —— 总量必须 ≤ limit，
    # 否则 core/practice_store.freeze 的硬校验直接把整次出题打挂（线上事故）。
    hist_limit = limit
    trimmed_material = ""
    if material.strip():
        trimmed_material = _fit_material(material.strip(), 28000 if limit >= 32000 else _MATERIAL_BUDGET)
        if not trimmed_material:
            raise ValueError("检索材料过长，无法保留完整题目，请缩小出题范围")
        hist_limit = max(limit - len(trimmed_material) - 400, 1200)
    recent: list[str] = []
    remaining = hist_limit
    for message in reversed(entries):
        role, content = message.get("role"), message.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str) or not content.strip():
            continue
        prefix = f"{role}: "
        separator = 2 if recent else 0
        room = remaining - separator
        if room <= len(prefix):
            break
        if role == "user":
            attached = _attachment_source_text(message.get("attachments"))
            body = (attached + "\n" + content) if attached else content
            entry = prefix + body[: room - len(prefix)]
        else:
            entry = prefix + content[-(room - len(prefix)) :]
        recent.append(entry)
        remaining -= len(entry) + separator
        if remaining <= 0:
            break
    snapshot = "\n\n".join(reversed(recent))
    if not material.strip():
        return snapshot
    label = (material_label or "检索材料").strip()
    parts = [
        f"【{label}（出题依据，题目必须出自以下材料，材料不足时宁少勿编）】",
        trimmed_material,
        "【对话上下文（含历史出过的题，仅供避重、变式与衔接，不是主要出题来源）】",
        snapshot or "（无）",
    ]
    return "\n\n".join(parts)[:limit]


class PracticeService:
    def __init__(self, generator: PracticeGenerator, store: PracticeRepository):
        self.generator = generator
        self.store = store

    async def generate(
        self,
        owner: str,
        sid: str,
        message_id: int,
        question: str,
        history: list[dict],
        extra_attachments: list[dict] | None = None,
        material: str = "",
        material_label: str = "",
    ) -> dict:
        # extra_attachments = 本轮请求带的附件：此时 user 消息还没写进库，
        # 只靠 history 会漏掉"带着文件直接说出题"这一种情况。
        # material = 检索到的资料库/网页材料（service/practice_material.py），
        # 只在真有材料时由调用方传入：注入的 service 替身可能还是旧签名。
        source = freeze_source_snapshot(
            history,
            limit=32000 if material else 16000,
            extra_attachments=extra_attachments,
            material=material,
            material_label=material_label,
        )
        draft = validate_draft(await self.generator.generate(question, source))
        check_original_answers(draft, source)
        # Once started, SQLite commit must finish before cancellation cleanup reads
        # the message. Keep the event loop free while the synchronous repository writes.
        write = asyncio.create_task(
            asyncio.to_thread(self.store.freeze, owner, sid, message_id, draft, source, self.generator.model)
        )
        try:
            return await asyncio.shield(write)
        except asyncio.CancelledError:
            while not write.done():
                try:
                    await asyncio.shield(write)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            # Observe errors even when cancellation wins. The original cancellation
            # remains the caller's outcome; cleanup can now retrieve committed parts.
            if not write.cancelled():
                write.exception()
            raise
