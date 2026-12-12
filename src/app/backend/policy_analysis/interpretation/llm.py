"""Minimal OpenAI-compatible chat client used by the narrative stage."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import httpx

from policy_analysis.interpretation.differ import Lexicon
from policy_analysis.interpretation.prompts import (
    PREDICTION_TOPUP_PROMPT,
    REPAIR_PROMPT,
    build_user_prompt,
    system_prompt,
)

_logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """Raised when the narrative stage cannot produce usable JSON."""


@dataclass(frozen=True)
class LLMResponse:
    content: str
    model: str
    repaired: bool = False


class ChatClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout: float = 180.0,
        temperature: float = 0.2,
        max_output_tokens: int = 4096,
        trust_env: bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._endpoint = _endpoint(base_url)
        self._api_key = api_key
        self._model = model
        self._timeout = timeout
        self._temperature = temperature
        self._max_output_tokens = max_output_tokens
        self._trust_env = trust_env
        self._transport = transport

    @property
    def model(self) -> str:
        return self._model

    def complete(self, system: str, user: str) -> str:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        payload = {
            "model": self._model,
            "temperature": self._temperature,
            "max_tokens": self._max_output_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        try:
            with httpx.Client(
                timeout=self._timeout,
                transport=self._transport,
                trust_env=self._trust_env,
                follow_redirects=False,
            ) as client:
                response = client.post(self._endpoint, json=payload, headers=headers)
        except httpx.HTTPError as error:
            raise LLMError(f"调用大模型失败：{type(error).__name__}") from None
        if response.status_code >= 400:
            raise LLMError(f"大模型返回 HTTP {response.status_code}{_error_detail(response, self._api_key)}")
        try:
            data = response.json()
            choice = data["choices"][0]
            content = choice["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMError("大模型响应不是预期的 chat completion 结构") from None
        if not isinstance(content, str) or not content.strip():
            if _finish_reason(choice) == "length":
                raise LLMError(
                    "大模型输出被截断（推理型模型会先用思考 token 占满预算），"
                    "请提高 llm.max_output_tokens 或换用非推理模型"
                )
            raise LLMError("大模型返回了空内容")
        return content


def _finish_reason(choice: Any) -> str | None:
    reason = choice.get("finish_reason") if isinstance(choice, dict) else None
    return reason if isinstance(reason, str) else None


def _error_detail(response: httpx.Response, api_key: str) -> str:
    """Append a short, key-redacted excerpt of the error body to the message.

    Providers answer 4xx/5xx with a JSON explanation (wrong model, quota,
    upstream timeout); keeping it out of the message made a gateway timeout
    look like a generic 503 in the task log.
    """
    try:
        text = " ".join(response.text.split())
    except Exception:  # noqa: BLE001 - a broken body must not mask the status
        return ""
    if not text:
        return ""
    if api_key:
        text = text.replace(api_key, "***")
    return f"：{text[:200]}"


def _endpoint(base_url: str) -> str:
    base = base_url.strip().rstrip("/")
    if not base:
        raise LLMError("未配置大模型地址")
    if base.endswith("/chat/completions"):
        return base
    if base.endswith("/v1"):
        return f"{base}/chat/completions"
    return f"{base}/v1/chat/completions"


def extract_json(text: str) -> dict[str, Any]:
    """Pull the first balanced JSON object out of a model reply."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[-1]
        if stripped.rstrip().endswith("```"):
            stripped = stripped.rstrip()[:-3]
    start = stripped.find("{")
    if start < 0:
        raise LLMError("响应中没有 JSON 对象")
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(stripped)):
        char = stripped[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    parsed = json.loads(stripped[start : index + 1])
                except json.JSONDecodeError as error:
                    raise LLMError(f"JSON 解析失败：{error.msg}") from None
                if not isinstance(parsed, dict):
                    raise LLMError("响应 JSON 不是对象")
                return parsed
    raise LLMError("响应中的 JSON 不完整")


REQUIRED_KEYS = ("headline", "one_liner", "sections", "readings", "institutional", "predictions", "caveats")


def _missing_keys(payload: dict[str, Any]) -> list[str]:
    return [key for key in REQUIRED_KEYS if key not in payload]


MIN_PREDICTIONS = 3


def interpret(
    diff: dict[str, Any],
    lexicon: Lexicon,
    client: ChatClient,
    *,
    max_input_chars: int = 60000,
) -> tuple[dict[str, Any], LLMResponse]:
    user_prompt = build_user_prompt(diff, lexicon, max_chars=max_input_chars)
    raw = client.complete(system_prompt(diff), user_prompt)
    repaired = False
    try:
        payload = extract_json(raw)
    except LLMError as error:
        payload = _repair(diff, lexicon, client, str(error), max_input_chars)
        repaired = True
    else:
        missing = _missing_keys(payload)
        if missing:
            payload = _repair(diff, lexicon, client, f"缺少字段 {missing}", max_input_chars)
            repaired = True
    payload, topped_up = _top_up_predictions(diff, lexicon, client, payload, max_input_chars)
    return payload, LLMResponse(content=raw, model=client.model, repaired=repaired or topped_up)


def _top_up_predictions(
    diff: dict[str, Any],
    lexicon: Lexicon,
    client: ChatClient,
    payload: dict[str, Any],
    max_input_chars: int,
) -> tuple[dict[str, Any], bool]:
    """Ask once more when the model skipped the falsifiable predictions.

    Annual meetings with a thin year-on-year diff often come back with an empty
    ``predictions`` list, which leaves the 判断台账 blank. One focused, cheap
    call is worth it; a failure here must never sink the whole interpretation.
    """
    existing = [item for item in payload.get("predictions") or [] if isinstance(item, dict)]
    if len(existing) >= MIN_PREDICTIONS:
        return payload, False
    prompt = PREDICTION_TOPUP_PROMPT.format(
        meeting_date=str((diff.get("meeting") or {}).get("occurred_on") or "会议日期"),
        body=build_user_prompt(diff, lexicon, max_chars=max_input_chars),
    )
    try:
        extra = extract_json(client.complete(system_prompt(diff), prompt))
    except LLMError as error:
        _logger.warning("补充可证伪判断失败，保留原有判断：%s", error)
        return payload, False
    merged = list(existing)
    seen = {_prediction_key(item) for item in existing}
    for item in extra.get("predictions") or []:
        if not isinstance(item, dict):
            continue
        key = _prediction_key(item)
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
    if len(merged) <= len(existing):
        return payload, False
    return {**payload, "predictions": merged[:5]}, True


def _prediction_key(prediction: dict[str, Any]) -> tuple[str, str, str]:
    claim = str(prediction.get("claim") or "").strip()
    verify_by = str(prediction.get("verify_by") or "").strip()
    indicator = str(prediction.get("verify_indicator") or "").strip()
    return claim, verify_by, indicator


def _repair(
    diff: dict[str, Any],
    lexicon: Lexicon,
    client: ChatClient,
    error: str,
    max_input_chars: int,
) -> dict[str, Any]:
    _logger.warning("大模型输出不合格，尝试修复一次：%s", error)
    body = build_user_prompt(diff, lexicon, max_chars=max_input_chars)
    prompt = REPAIR_PROMPT.format(error=error, body=body)
    raw = client.complete(system_prompt(diff), prompt)
    payload = extract_json(raw)
    missing = _missing_keys(payload)
    if missing:
        raise LLMError(f"修复后仍缺少字段：{missing}")
    return payload
