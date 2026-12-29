import ast
import asyncio
import importlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


def adapter_module():
    return importlib.import_module("service.practice_deepseek")


class Client:
    def __init__(self, responses):
        self.responses = list(responses)
        self.bindings = []
        self.messages = []

    def bind(self, **kwargs):
        self.bindings.append(kwargs)
        return self

    async def ainvoke(self, messages):
        self.messages.append(messages)
        value = self.responses.pop(0)
        if isinstance(value, BaseException):
            raise value
        return SimpleNamespace(content=value)


def test_schema_example_parser_contracts_share_types_and_reject_other_contract():
    module = adapter_module()
    generate, assess = module.GENERATE_PAIR, module.ASSESS_PAIR
    assert generate.contract == "agent_hub.practice.generate.v1"
    assert assess.contract == "agent_hub.practice.assess.v1"
    for pair in (generate, assess):
        assert pair.schema == pair.model_type.model_json_schema()
        assert isinstance(pair.parse(json.dumps(pair.example)), pair.model_type)
    with pytest.raises(ValueError):
        generate.parse(json.dumps(assess.example))
    with pytest.raises(ValueError):
        assess.parse(json.dumps(generate.example))


def test_default_json_mode_is_bound_per_call_without_mutating_client():
    module = adapter_module()
    client = Client([json.dumps(module.GENERATE_PAIR.example)])
    adapter = module.DeepSeekPracticeAdapter(client, configured_model=module.MODEL)
    result = asyncio.run(adapter.generate("考我", "json material"))
    assert result.title
    assert client.bindings == [{"response_format": {"type": "json_object"}}]
    assert "json" in json.dumps(client.messages, ensure_ascii=False).lower()
    assert module.GENERATE_PAIR.contract in json.dumps(client.messages)
    assert not hasattr(client, "response_format")


@pytest.mark.parametrize("first", [" ", '{"title":', "{}"])
def test_invalid_generation_retries_once_then_uses_valid_draft(first):
    module = adapter_module()
    client = Client([first, json.dumps(module.GENERATE_PAIR.example)])
    result = asyncio.run(module.DeepSeekPracticeAdapter(client).generate("出题", "source"))
    assert result.title
    assert len(client.messages) == 2


def test_repeated_invalid_generation_raises_after_one_retry():
    module = adapter_module()
    client = Client([" ", " ", json.dumps(module.GENERATE_PAIR.example)])
    with pytest.raises(ValueError):
        asyncio.run(module.DeepSeekPracticeAdapter(client).generate("出题", "source"))
    assert len(client.messages) == 2


def test_wrong_contract_assessment_retries_and_disabling_json_mode_is_explicit():
    module = adapter_module()
    client = Client([json.dumps(module.GENERATE_PAIR.example), json.dumps(module.ASSESS_PAIR.example)])
    result = asyncio.run(
        module.DeepSeekPracticeAdapter(client, json_mode=False).assess(
            {"question": {"prompt": "original"}, "answer": "student", "rubric": "frozen", "source_snapshot": "source"}
        )
    )
    assert result.verdict == "partial"
    assert client.bindings == []
    assert len(client.messages) == 2
    assert "student" in client.messages[0][1]["content"]


def test_adapter_rejects_other_model_and_cancellation_is_not_retried():
    """★ 2026-12-02 改：模型名默认**允许覆盖**，只有显式 strict_model 才拒。

    原来无条件拒，导致线上 .env 是 deepseek-chat 时整条练习链路起不来；
    实测 deepseek-chat 生成与评阅都正常，模型名不该是硬约束。
    这里两个方向都断言：不钉死时放行并记住实际模型名，钉死时才抛。
    """
    module = adapter_module()
    adapter = module.DeepSeekPracticeAdapter(Client([]), configured_model="different")
    assert adapter.model_name == "different"
    with pytest.raises(ValueError, match="deepseekv4.1flash-1017"):
        module.DeepSeekPracticeAdapter(Client([]), configured_model="different", strict_model=True)
    client = Client([asyncio.CancelledError()])
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(module.DeepSeekPracticeAdapter(client).generate("考我", "source"))
    assert len(client.messages) == 1


def test_business_services_have_no_framework_vendor_or_storage_imports():
    forbidden = {"fastapi", "langchain", "langchain_core", "langchain_openai", "sqlite3"}
    for name in ("practice.py", "practice_review.py"):
        tree = ast.parse((Path(__file__).parents[1] / "service" / name).read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports = [item.name for item in node.names]
            elif isinstance(node, ast.ImportFrom):
                imports = [node.module or ""]
            else:
                continue
            assert not any(
                name.split(".")[0] in forbidden or "deepseek" in name or "config" in name for name in imports
            )


def test_valid_json_with_length_finish_is_rejected_and_retried():
    module = adapter_module()

    class TruncatedClient(Client):
        async def ainvoke(self, messages):
            result = await super().ainvoke(messages)
            result.response_metadata = {"finish_reason": "length" if len(self.messages) == 1 else "stop"}
            return result

    client = TruncatedClient([json.dumps(module.ASSESS_PAIR.example)] * 2)
    result = asyncio.run(module.DeepSeekPracticeAdapter(client).assess({"answer": "student"}))
    assert result.verdict == "partial"
    assert len(client.messages) == 2


def test_native_async_cancellation_closes_call_and_never_retries():
    module = adapter_module()

    async def scenario():
        entered, closed = asyncio.Event(), asyncio.Event()

        class PendingClient(Client):
            async def ainvoke(self, messages):
                self.messages.append(messages)
                entered.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    closed.set()

        client = PendingClient([])
        task = asyncio.create_task(module.DeepSeekPracticeAdapter(client).assess({}))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert closed.is_set()
        assert len(client.messages) == 1

    asyncio.run(scenario())


def test_schema_only_verifier_needs_no_credentials_or_production_database(tmp_path):
    import os

    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, DEEPSEEK_API_KEY="")
    result = subprocess.run(
        [sys.executable, str(root / "tools" / "verify_practice_model.py"), "--schema-only"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "agent_hub.practice.generate.v1" in result.stdout
    assert "agent_hub.practice.assess.v1" in result.stdout
    assert list(tmp_path.iterdir()) == []


def test_composition_import_is_lazy_and_adapter_uses_expected_options(monkeypatch):
    from service import practice_dependencies
    from service.practice_deepseek import MODEL

    calls = []
    config = SimpleNamespace(DEEPSEEK_MODEL=MODEL, PRACTICE_JSON_MODE=True, PRACTICE_OUTPUT_TOKENS=7168)
    client = object()

    def get_llm(**kwargs):
        calls.append(kwargs)
        return client

    monkeypatch.setitem(sys.modules, "core.config", config)
    monkeypatch.setitem(sys.modules, "core.llm", SimpleNamespace(get_llm=get_llm))
    import core

    monkeypatch.setattr(core, "config", config, raising=False)
    adapter = practice_dependencies._adapter()
    assert adapter.client is client
    assert calls == [{"temperature": 0.1, "max_tokens": 7168}]


def test_retry_returns_accepted_questions_not_last_batch_with_equal_length():
    module = adapter_module()

    def payload(stems):
        result = module.GENERATE_PAIR.example
        sample = result["questions"][0]
        result["questions"] = [
            {**sample, "question_id": f"q{i}", "prompt": stem}
            for i, stem in enumerate(stems, 1)
        ]
        return json.dumps(result)

    first = ["第一题：___", "第二题：___"]
    final = ["第三题：___", "第三题：___", "第三题：___"]
    client = Client([payload(first), payload(final)])
    result = asyncio.run(module.DeepSeekPracticeAdapter(client).generate("出3道题", "source"))
    assert [q.prompt for q in result.questions] == [*first, final[0]]
    assert [q.question_id for q in result.questions] == ["q1", "q2", "q3"]
