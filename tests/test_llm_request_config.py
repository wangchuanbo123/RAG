"""Validate request extensions without allowing prompt or execution overrides."""

import pytest

from app.core.config import _env_llm_extra_body


def test_request_options_inherit_independently_and_can_be_cleared(monkeypatch):
    original = {"thinking": {"type": "enabled"}, "reasoning_effort": "high"}
    monkeypatch.delenv("ANSWER_LLM_EXTRA_BODY_JSON", raising=False)
    result = _env_llm_extra_body("ANSWER_LLM_EXTRA_BODY_JSON", original)
    result["thinking"]["type"] = "disabled"
    assert original["thinking"]["type"] == "enabled"
    monkeypatch.setenv("ANSWER_LLM_EXTRA_BODY_JSON", "{}")
    assert _env_llm_extra_body("ANSWER_LLM_EXTRA_BODY_JSON", original) == {}


@pytest.mark.parametrize("value", ["[]", "null", "broken-secret-json", '{"temperature":NaN}'])
def test_invalid_options_fail_without_echoing_configuration(monkeypatch, value):
    monkeypatch.setenv("LLM_EXTRA_BODY_JSON", value)
    with pytest.raises(ValueError) as error:
        _env_llm_extra_body("LLM_EXTRA_BODY_JSON")
    assert "LLM_EXTRA_BODY_JSON" in str(error.value)
    assert value not in str(error.value)


@pytest.mark.parametrize("field", ["model", "messages", "stream", "stream_options", "tools", "tool_choice"])
def test_application_controlled_fields_cannot_be_overridden(monkeypatch, field):
    import json

    monkeypatch.setenv("LLM_EXTRA_BODY_JSON", json.dumps({field: "override"}))
    with pytest.raises(ValueError, match="application-controlled"):
        _env_llm_extra_body("LLM_EXTRA_BODY_JSON")
