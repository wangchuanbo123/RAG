"""Model options propagate through configured purposes without leaking payloads."""

from dataclasses import replace

import pytest

from app.core import config
from rag.providers import factory
from rag.providers.profiles import ModelProfile, get_llm_profile


def test_configured_purposes_and_inherited_extraction_keep_request_options(monkeypatch):
    options = {'thinking': {'type': 'enabled'}, 'reasoning_effort': 'high'}
    for purpose in ('ANSWER', 'REWRITE', 'ROUTER'):
        monkeypatch.setattr(config, purpose + '_LLM_EXTRA_BODY', options)
        monkeypatch.setattr(config, purpose + '_LLM_PROVIDER', 'openai_compatible')
        monkeypatch.setattr(config, purpose + '_LLM_MODEL', 'deepseek-flash')
        monkeypatch.setattr(config, purpose + '_LLM_API_KEY', 'synthetic-key')
        monkeypatch.setattr(config, purpose + '_LLM_BASE_URL', 'https://model.invalid')
    monkeypatch.setattr(config, 'GRAPH_EXTRACTION_PROVIDER', 'current')
    monkeypatch.setattr(config, 'GRAPH_ESCALATION_PROVIDER', 'current')
    factory.get_llm_provider.cache_clear()
    try:
        for purpose in ('answer', 'rewrite', 'router', 'extraction', 'graph_escalation'):
            profile = get_llm_profile(purpose)
            assert profile.extra_body == options
            assert factory.get_llm_provider(purpose).extra_body == options
        profile.extra_body['thinking']['type'] = 'disabled'
        assert get_llm_profile('answer').extra_body['thinking']['type'] == 'enabled'
    finally:
        factory.get_llm_provider.cache_clear()


def test_options_change_profile_fingerprint_without_publishing_request_body():
    profile = ModelProfile(
        'answer', 'openai_compatible', 'deepseek-flash', api_key='synthetic-secret',
        extra_body={'thinking': {'type': 'enabled'}, 'reasoning_effort': 'high'},
    )
    reordered = replace(profile, extra_body={'reasoning_effort': 'high', 'thinking': {'type': 'enabled'}})
    different = replace(profile, extra_body={'thinking': {'type': 'disabled'}})
    assert profile.profile_id == reordered.profile_id
    assert profile.profile_id != different.profile_id
    assert 'extra_body' not in profile.as_dict()
    assert 'thinking' not in repr(profile) and 'synthetic-secret' not in repr(profile)


def test_empty_options_keep_previous_factory_constructor_contract(monkeypatch):
    calls = []
    monkeypatch.setattr('rag.providers.llm.OpenAICompatibleLLMProvider', lambda **kwargs: calls.append(kwargs))
    factory.create_llm_provider(
        provider='openai_compatible', model='test', api_key='synthetic', base_url='https://model.invalid',
    )
    assert 'extra_body' not in calls[0]


@pytest.mark.parametrize('provider', ['ollama', 'anthropic_compatible'])
def test_unsupported_protocol_does_not_silently_ignore_request_options(provider):
    with pytest.raises(ValueError, match='OpenAI-compatible'):
        factory.create_llm_provider(
            provider=provider, model='test', api_key='synthetic', base_url='https://model.invalid',
            extra_body={'thinking': {'type': 'enabled'}},
        )
