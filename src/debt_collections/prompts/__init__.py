"""Prompt factory.

Each agent has a versioned prompt factory that composes typed sections into
a final system prompt, asserts the token budget, and returns metadata for
observability and the self-learning loop.

Public surface:

    from debt_collections.prompts import (
        PROMPT_REGISTRY,
        AssessmentPromptFactory,
        ResolutionPromptFactory,
        FinalNoticePromptFactory,
        SummarizerPromptFactory,
        RenderedPrompt,
    )

Versioning:
    AssessmentPromptFactory.versions["v1"](ctx) -> RenderedPrompt

The registry is what activities consult at runtime. The self-learning loop
publishes new versions and updates the registry pointer.
"""
from debt_collections.prompts.base import (
    PromptFactory,
    PromptSection,
    RenderedPrompt,
)
from debt_collections.prompts.assessment import AssessmentPromptFactory
from debt_collections.prompts.resolution import ResolutionPromptFactory
from debt_collections.prompts.final_notice import FinalNoticePromptFactory
from debt_collections.prompts.summarizer import SummarizerPromptFactory
from debt_collections.prompts.registry import PROMPT_REGISTRY

__all__ = [
    "PROMPT_REGISTRY",
    "PromptFactory",
    "PromptSection",
    "RenderedPrompt",
    "AssessmentPromptFactory",
    "ResolutionPromptFactory",
    "FinalNoticePromptFactory",
    "SummarizerPromptFactory",
]
