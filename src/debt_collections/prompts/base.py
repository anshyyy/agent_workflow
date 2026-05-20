"""Prompt factory primitives.

A prompt is a composition of typed sections. Each section knows its header
and renders its body from a typed context. The factory assembles sections
in a fixed order and validates the result against the agent's token budget.

Why sections (rather than one big f-string):
  - Each section can be mutated independently by the self-learning loop.
  - We can inspect which section pushed the prompt over budget.
  - We can A/B specific sections (e.g. "objection playbook v2") without
    rewriting the rest.
  - Diffs in PRs read as semantic changes, not formatting noise.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, ClassVar, Generic, TypeVar

from debt_collections.budget import (
    BudgetSpec,
    DEFAULT_BUDGET,
    count_tokens,
    enforce_agent_budget,
)


# ---------------------------------------------------------------------------
# Section primitive
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PromptSection:
    """A single labelled block of prompt text.

    Sections are immutable and join with one blank line between them. The
    header is rendered as a markdown-style heading; modern OpenAI/Anthropic
    models read these reliably without any prefix tricks.
    """

    name: str            # internal id, e.g. "identity", "policy"
    header: str          # rendered heading, e.g. "ROLE"
    body: str            # the actual instruction text

    def render(self) -> str:
        body = self.body.strip()
        if not body:
            return ""
        return f"## {self.header}\n{body}"


# ---------------------------------------------------------------------------
# Rendered prompt
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RenderedPrompt:
    """The output of a factory's render call.

    Carries the assembled text plus the metadata needed by activities to
    enforce budgets and by the self-learning loop to attribute outcomes
    back to a specific prompt version.
    """

    agent: str                       # "assessment" | "resolution" | "final_notice" | "summarizer"
    version: str                     # e.g. "v1"
    system_prompt: str               # the assembled text — pass to the model
    handoff_text: str = ""           # the slotted handoff payload (counted separately)
    sections: tuple[PromptSection, ...] = field(default_factory=tuple)
    system_tokens: int = 0
    handoff_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.system_tokens + self.handoff_tokens


# ---------------------------------------------------------------------------
# Factory base
# ---------------------------------------------------------------------------

CtxT = TypeVar("CtxT")

VersionFn = Callable[["PromptFactory[Any]", Any], list[PromptSection]]


class PromptFactory(ABC, Generic[CtxT]):
    """Base class for agent prompt factories.

    Subclasses declare a class-level `versions` mapping of name -> assembly
    function. Each assembly function receives the factory instance and the
    typed context, and returns an ordered list of PromptSection.

    The default version is whatever subclasses set in `DEFAULT_VERSION`.
    The self-learning loop swaps `DEFAULT_VERSION` (or per-call version)
    when it wants to try a candidate.
    """

    AGENT: ClassVar[str]
    DEFAULT_VERSION: ClassVar[str]
    HANDOFF_BUDGET: ClassVar[int] = 0  # max bytes reserved for inbound handoff

    versions: ClassVar[dict[str, VersionFn]] = {}

    def __init__(self, budget: BudgetSpec = DEFAULT_BUDGET) -> None:
        self.budget = budget

    # ----- public API -----

    def render(self, ctx: CtxT, *, version: str | None = None, handoff: str = "") -> RenderedPrompt:
        ver = version or self.DEFAULT_VERSION
        if ver not in self.versions:
            raise KeyError(f"{type(self).__name__} has no prompt version {ver!r}")
        sections = self.versions[ver](self, ctx)
        body = "\n\n".join(s.render() for s in sections if s.body.strip())
        # Enforce the budget. enforce_agent_budget raises on violation; we
        # never return a RenderedPrompt that exceeds the cap.
        sys_t, hand_t = enforce_agent_budget(body, handoff, spec=self.budget)
        return RenderedPrompt(
            agent=self.AGENT,
            version=ver,
            system_prompt=body,
            handoff_text=handoff,
            sections=tuple(sections),
            system_tokens=sys_t,
            handoff_tokens=hand_t,
        )

    # ----- subclass hook for shared section content -----

    @abstractmethod
    def _ctx_tokens(self, ctx: CtxT) -> int:
        """Return the approximate token cost of the context-derived data.
        Used in tests/diagnostics to make budget math inspectable."""
