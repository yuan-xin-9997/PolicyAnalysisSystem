from __future__ import annotations

import json

import httpx
import pytest
from policy_analysis.interpretation.differ import load_lexicon
from policy_analysis.interpretation.llm import (
    ChatClient,
    LLMError,
    _endpoint,
    extract_json,
    interpret,
)

PREDICTIONS = [
    {
        "claim": "春季将出台一份扩大内需的文件",
        "verify_indicator": "国务院常务会议议题",
        "verify_by": "2099-03-31",
        "falsified_if": "到 3 月底没有相关文件",
        "confidence": "medium",
    },
    {
        "claim": "专项债额度不低于上一年",
        "verify_indicator": "预算报告",
        "verify_by": "2099-03-05",
        "falsified_if": "预算报告里的额度低于上一年",
        "confidence": "low",
    },
    {
        "claim": "就业指标仍是首要目标",
        "verify_indicator": "政府工作报告表述",
        "verify_by": "2099-03-05",
        "falsified_if": "首要目标改成别的指标",
        "confidence": "high",
    },
]

VALID = {
    "headline": "定调 2027",
    "one_liner": "稳字当头",
    "sections": [],
    "readings": [],
    "institutional": [],
    "predictions": PREDICTIONS,
    "caveats": ["样本偏差"],
}


def test_endpoint_accepts_three_common_base_url_forms() -> None:
    assert _endpoint("https://api.example.com") == "https://api.example.com/v1/chat/completions"
    assert _endpoint("https://api.example.com/v1") == "https://api.example.com/v1/chat/completions"
    assert (
        _endpoint("https://api.example.com/v1/chat/completions")
        == "https://api.example.com/v1/chat/completions"
    )


def test_endpoint_rejects_empty_base() -> None:
    with pytest.raises(LLMError):
        _endpoint("   ")


def test_extract_json_handles_fences_and_surrounding_prose() -> None:
    fenced = "```json\n" + json.dumps(VALID, ensure_ascii=False) + "\n```"
    assert extract_json(fenced)["headline"] == "定调 2027"
    prose = "好的，下面是结果：\n" + json.dumps(VALID, ensure_ascii=False) + "\n希望有帮助。"
    assert extract_json(prose)["one_liner"] == "稳字当头"


def test_extract_json_respects_braces_inside_strings() -> None:
    payload = dict(VALID)
    payload["headline"] = "含 {大括号} 的标题"
    raw = "前缀 " + json.dumps(payload, ensure_ascii=False) + " 后缀"
    assert extract_json(raw)["headline"] == "含 {大括号} 的标题"


def test_extract_json_rejects_garbage() -> None:
    with pytest.raises(LLMError):
        extract_json("完全没有 JSON")
    with pytest.raises(LLMError):
        extract_json('{"a": 1')


def _completion(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def test_client_posts_openai_compatible_payload_and_headers() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return _completion("ok")

    client = ChatClient(
        "https://api.example.com/v1",
        "secret-key",
        "demo-model",
        transport=httpx.MockTransport(handler),
    )
    assert client.complete("sys", "user") == "ok"
    assert seen["url"] == "https://api.example.com/v1/chat/completions"
    assert seen["auth"] == "Bearer secret-key"
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["model"] == "demo-model"
    assert body["messages"][0]["content"] == "sys"


def test_client_surfaces_http_errors_without_leaking_secrets() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(401, json={"error": "bad key"})

    client = ChatClient(
        "https://api.example.com", "super-secret", "m", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(LLMError) as error:
        client.complete("s", "u")
    assert "401" in str(error.value)
    assert "super-secret" not in str(error.value)


def test_client_keeps_provider_error_detail_but_redacts_the_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(
            503,
            json={"error": {"message": "所有提供商均不可用（主账号：超时）", "key": "super-secret"}},
        )

    client = ChatClient(
        "https://api.example.com/v1", "super-secret", "m", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(LLMError) as error:
        client.complete("s", "u")
    message = str(error.value)
    assert "503" in message
    assert "所有提供商均不可用" in message
    assert "super-secret" not in message
    assert "***" in message


def test_client_reports_truncated_output_as_length_not_empty() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": ""}, "finish_reason": "length"},
                ]
            },
        )

    client = ChatClient("https://api.example.com/v1", "", "m", transport=httpx.MockTransport(handler))
    with pytest.raises(LLMError) as error:
        client.complete("s", "u")
    assert "截断" in str(error.value)
    assert "max_output_tokens" in str(error.value)


def test_interpret_repairs_once_when_first_reply_is_not_json() -> None:
    replies = iter(["这不是 JSON", json.dumps(VALID, ensure_ascii=False)])

    class Stub:
        model = "stub"

        def complete(self, system: str, user: str) -> str:
            del system, user
            return next(replies)

    payload, response = interpret({}, load_lexicon(), Stub())  # type: ignore[arg-type]
    assert payload["headline"] == "定调 2027"
    assert response.repaired is True


def test_interpret_repairs_when_required_keys_are_missing() -> None:
    broken = {key: value for key, value in VALID.items() if key != "predictions"}
    replies = iter([json.dumps(broken, ensure_ascii=False), json.dumps(VALID, ensure_ascii=False)])

    class Stub:
        model = "stub"

        def complete(self, system: str, user: str) -> str:
            del system, user
            return next(replies)

    payload, response = interpret({}, load_lexicon(), Stub())  # type: ignore[arg-type]
    assert "predictions" in payload
    assert response.repaired is True


def test_interpret_raises_when_repair_also_fails() -> None:
    class Stub:
        model = "stub"

        def complete(self, system: str, user: str) -> str:
            del system, user
            return "still not json"

    with pytest.raises(LLMError):
        interpret({}, load_lexicon(), Stub())  # type: ignore[arg-type]


def test_interpret_tops_up_missing_predictions_once() -> None:
    thin = {**VALID, "predictions": []}
    replies = iter(
        [
            json.dumps(thin, ensure_ascii=False),
            json.dumps({"predictions": PREDICTIONS}, ensure_ascii=False),
        ]
    )
    seen: list[str] = []

    class Stub:
        model = "stub"

        def complete(self, system: str, user: str) -> str:
            del system
            seen.append(user)
            return next(replies)

    payload, response = interpret({}, load_lexicon(), Stub())  # type: ignore[arg-type]
    assert len(seen) == 2
    assert "predictions" in seen[1]
    assert len(payload["predictions"]) == 3
    assert response.repaired is True


def test_interpret_keeps_payload_when_top_up_fails() -> None:
    thin = {**VALID, "predictions": []}
    replies = iter([json.dumps(thin, ensure_ascii=False)])

    class Stub:
        model = "stub"

        def complete(self, system: str, user: str) -> str:
            del system, user
            try:
                return next(replies)
            except StopIteration:
                raise LLMError("补充判断也失败了") from None

    payload, response = interpret({}, load_lexicon(), Stub())  # type: ignore[arg-type]
    assert payload["predictions"] == []
    assert payload["headline"] == "定调 2027"
    assert response.repaired is False


def test_client_can_ignore_environment_proxies(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return _completion("ok")

    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("NO_PROXY", "")
    client = ChatClient(
        "http://10.0.0.5:8000/v1",
        "",
        "local-model",
        trust_env=False,
        transport=httpx.MockTransport(handler),
    )
    assert client.complete("s", "u") == "ok"
    assert captured["url"] == "http://10.0.0.5:8000/v1/chat/completions"
