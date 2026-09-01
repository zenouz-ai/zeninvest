"""Request kwargs for the current committee / planner model families.

GPT-5.6 Chat Completions rejects ``temperature`` when reasoning is on, and
cannot combine function tools with ``reasoning_effort`` other than ``none``.
Claude Sonnet 5 defaults to high effort (adaptive thinking); we pin medium so
unit-price savings are not eaten by extra thinking tokens.
"""

from __future__ import annotations

from typing import Any


ANTHROPIC_STRATEGY_EFFORT = "medium"
OPENAI_CHAT_REASONING_EFFORT = "none"
OPENAI_RESPONSES_REASONING_EFFORT = "low"


def is_openai_reasoning_model(model: str) -> bool:
    name = (model or "").lower()
    return name.startswith(("gpt-5", "o3", "o4"))


def anthropic_output_config(*, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Claude Messages ``output_config`` with a cost-capped effort level."""
    config: dict[str, Any] = {"effort": ANTHROPIC_STRATEGY_EFFORT}
    if extra:
        config.update(extra)
    return config


def openai_chat_kwargs(
    *,
    model: str,
    messages: list[dict[str, Any]],
    max_tokens: int,
    temperature: float | None = None,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | None = None,
    response_format: dict[str, Any] | None = None,
    reasoning_effort: str | None = OPENAI_CHAT_REASONING_EFFORT,
) -> dict[str, Any]:
    """Chat Completions kwargs compatible with GPT-4o and GPT-5.6."""
    kwargs: dict[str, Any] = {"model": model, "messages": messages}
    if is_openai_reasoning_model(model):
        kwargs["max_completion_tokens"] = max_tokens
        if reasoning_effort:
            kwargs["reasoning_effort"] = reasoning_effort
    else:
        kwargs["max_tokens"] = max_tokens
        if temperature is not None:
            kwargs["temperature"] = temperature
    if tools is not None:
        kwargs["tools"] = tools
        if tool_choice is not None:
            kwargs["tool_choice"] = tool_choice
    if response_format is not None:
        kwargs["response_format"] = response_format
    return kwargs


def openai_responses_kwargs(
    *,
    model: str,
    instructions: str,
    input_payload: str,
    max_output_tokens: int,
    temperature: float | None = None,
    reasoning_effort: str = OPENAI_RESPONSES_REASONING_EFFORT,
) -> dict[str, Any]:
    """Responses API kwargs compatible with GPT-4o and GPT-5.6."""
    kwargs: dict[str, Any] = {
        "model": model,
        "instructions": instructions,
        "input": input_payload,
        "max_output_tokens": max_output_tokens,
    }
    if is_openai_reasoning_model(model):
        kwargs["reasoning"] = {"effort": reasoning_effort}
    elif temperature is not None:
        kwargs["temperature"] = temperature
    return kwargs
