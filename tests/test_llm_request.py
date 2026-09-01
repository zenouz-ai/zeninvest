"""Helpers for current OpenAI / Anthropic request shapes."""

from src.utils.llm_request import (
    anthropic_output_config,
    is_openai_reasoning_model,
    openai_chat_kwargs,
    openai_responses_kwargs,
)


def test_anthropic_output_config_pins_medium_effort() -> None:
    assert anthropic_output_config() == {"effort": "medium"}
    merged = anthropic_output_config(extra={"format": {"type": "json_schema"}})
    assert merged["effort"] == "medium"
    assert merged["format"]["type"] == "json_schema"


def test_openai_chat_kwargs_for_gpt5_drop_temperature() -> None:
    kwargs = openai_chat_kwargs(
        model="gpt-5.6-terra",
        messages=[{"role": "user", "content": "hi"}],
        max_tokens=1024,
        temperature=0.4,
        tools=[{"type": "function"}],
        tool_choice="auto",
    )
    assert kwargs["max_completion_tokens"] == 1024
    assert kwargs["reasoning_effort"] == "none"
    assert "temperature" not in kwargs
    assert "max_tokens" not in kwargs
    assert kwargs["tools"][0]["type"] == "function"


def test_openai_chat_kwargs_for_gpt4o_keep_classic_sampling() -> None:
    kwargs = openai_chat_kwargs(
        model="gpt-4o",
        messages=[{"role": "user", "content": "hi"}],
        max_tokens=512,
        temperature=0.4,
    )
    assert kwargs["max_tokens"] == 512
    assert kwargs["temperature"] == 0.4
    assert "reasoning_effort" not in kwargs


def test_openai_responses_kwargs_for_luna_use_reasoning_block() -> None:
    kwargs = openai_responses_kwargs(
        model="gpt-5.6-luna",
        instructions="json",
        input_payload="{}",
        max_output_tokens=400,
        temperature=0.2,
    )
    assert kwargs["reasoning"] == {"effort": "low"}
    assert "temperature" not in kwargs
    assert is_openai_reasoning_model("gpt-5.6-luna")
