"""Purpose-specific model profiles independent from concrete SDKs."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass, field

from app.core import config


@dataclass(frozen=True)
class ModelProfile:
    purpose: str
    provider: str
    model: str
    api_key: str = field(default="", repr=False)
    base_url: str = ""
    required_capabilities: tuple[str, ...] = ()
    extra_body: dict = field(default_factory=dict, repr=False)

    def __post_init__(self):
        object.__setattr__(self, "extra_body", deepcopy(self.extra_body))

    @property
    def profile_id(self) -> str:
        raw = "|".join(
            (self.purpose, self.provider, self.model, self.base_url)
        )
        if self.extra_body:
            raw += "|" + json.dumps(self.extra_body, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def as_dict(self) -> dict:
        return {
            "purpose": self.purpose,
            "provider": self.provider,
            "model": self.model,
            "base_url": self.base_url,
            "required_capabilities": list(self.required_capabilities),
            "profile_id": self.profile_id,
        }


def get_llm_profile(purpose: str) -> ModelProfile:
    purpose = purpose.strip().lower()
    values = {
        "answer": (
            config.ANSWER_LLM_PROVIDER,
            config.ANSWER_LLM_MODEL,
            config.ANSWER_LLM_API_KEY,
            config.ANSWER_LLM_BASE_URL,
            ("generate", "stream"),
        ),
        "rewrite": (
            config.REWRITE_LLM_PROVIDER,
            config.REWRITE_LLM_MODEL,
            config.REWRITE_LLM_API_KEY,
            config.REWRITE_LLM_BASE_URL,
            ("generate",),
        ),
        "router": (
            config.ROUTER_LLM_PROVIDER,
            config.ROUTER_LLM_MODEL,
            config.ROUTER_LLM_API_KEY,
            config.ROUTER_LLM_BASE_URL,
            ("generate",),
        ),
    }
    if purpose == "extraction":
        if config.GRAPH_EXTRACTION_PROVIDER == "current":
            answer = get_llm_profile("answer")
            return ModelProfile(
                purpose="extraction",
                provider=answer.provider,
                model=answer.model,
                api_key=answer.api_key,
                base_url=answer.base_url,
                required_capabilities=("generate",),
                extra_body=answer.extra_body,
            )
        values[purpose] = (
            config.GRAPH_EXTRACTION_PROVIDER,
            config.GRAPH_EXTRACTION_MODEL,
            config.GRAPH_EXTRACTION_API_KEY,
            config.GRAPH_EXTRACTION_BASE_URL,
            ("generate",),
        )
    if purpose == "graph_escalation":
        # High-quality fallback model for empty or low-confidence extractions.
        extraction = get_llm_profile("extraction")
        provider = (
            config.GRAPH_ESCALATION_PROVIDER
            if config.GRAPH_ESCALATION_PROVIDER != "current"
            else extraction.provider
        )
        return ModelProfile(
            purpose="graph_escalation",
            provider=provider,
            model=config.GRAPH_ESCALATION_MODEL or extraction.model,
            api_key=config.GRAPH_ESCALATION_API_KEY or extraction.api_key,
            base_url=config.GRAPH_ESCALATION_BASE_URL or extraction.base_url,
            required_capabilities=("generate",),
            extra_body=extraction.extra_body if config.GRAPH_ESCALATION_PROVIDER == "current" else {},
        )
    if purpose not in values:
        raise ValueError(f"Unsupported model purpose: {purpose}")
    provider, model, api_key, base_url, capabilities = values[purpose]
    extra_body = {
        "answer": config.ANSWER_LLM_EXTRA_BODY,
        "rewrite": config.REWRITE_LLM_EXTRA_BODY,
        "router": config.ROUTER_LLM_EXTRA_BODY,
    }.get(purpose, {})
    return ModelProfile(
        purpose=purpose,
        provider=provider,
        model=model,
        api_key=api_key,
        base_url=base_url,
        required_capabilities=capabilities,
        extra_body=extra_body,
    )
