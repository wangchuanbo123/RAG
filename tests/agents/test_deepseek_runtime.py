"""Managed runtime request options share the application's selected profile."""

import json

import pytest

from app.agents.runtime import runtime_config, runtime_environment


@pytest.mark.parametrize("provider,remote,expected", [
    ("openai_compatible", True, True),
    ("anthropic_compatible", True, False),
    ("openai_compatible", False, False),
])
def test_native_extra_body_only_reaches_remote_openai_profile(monkeypatch, tmp_path, provider, remote, expected):
    from app.core import config

    options = {"thinking": {"type": "enabled"}, "reasoning_effort": "high"}
    monkeypatch.setattr(config, "ANSWER_LLM_PROVIDER", provider)
    monkeypatch.setattr(config, "ANSWER_LLM_BASE_URL", "https://api.deepseek.com" if remote else "")
    monkeypatch.setattr(config, "ANSWER_LLM_API_KEY", "synthetic-selected-key" if remote else "")
    monkeypatch.setattr(config, "ANSWER_LLM_MODEL", "deepseek-flash")
    monkeypatch.setattr(config, "ANSWER_LLM_EXTRA_BODY", options)
    monkeypatch.setenv("CODECODE_MODEL", "")
    monkeypatch.setenv("AGENT_BACKEND_PROFILES_JSON", "{}")
    native = runtime_config()["providers"]["rag"]
    assert ("body" in native) is expected
    if expected:
        assert native["body"] == options
        native["body"]["thinking"]["type"] = "disabled"
        assert options["thinking"]["type"] == "enabled"
        environment = runtime_environment(tmp_path, "synthetic-runtime-password")
        loaded = json.loads(environment["OPENCODE_CONFIG_CONTENT"])["providers"]["rag"]
        assert loaded["body"] == options
        assert loaded["settings"]["apiKey"] == "{env:RAG_AGENT_API_KEY}"


def test_empty_extra_body_keeps_native_default_request(monkeypatch):
    from app.core import config

    monkeypatch.setattr(config, "ANSWER_LLM_EXTRA_BODY", {})
    monkeypatch.setenv("AGENT_BACKEND_PROFILES_JSON", "{}")
    assert "body" not in runtime_config()["providers"]["rag"]
