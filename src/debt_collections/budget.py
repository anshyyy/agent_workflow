"""Token-budget enforcement.

The brief enforces two hard caps per agent:

  1. Agent total budget   = 2000 tokens  (system prompt + handoff summary)
  2. Handoff cap          =  500 tokens  (the summary slice within that 2000)

These are inspectable, not aspirational. Construction of an agent payload
that would violate them raises BudgetExceeded. The summarizer also calls
fits_handoff() to ensure its output is under the cap before returning.

We count with tiktoken's cl100k_base encoder. It is the encoding used by
gpt-4o / gpt-4o-mini / gpt-3.5-turbo and is a tight upper bound on what
the model sees as the system prompt.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import tiktoken


@lru_cache(maxsize=1)
def _enc():
    # cl100k_base covers gpt-4o family. If the model changes to something
    # using o200k_base, swap here; the limits stay the same.
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    if not text:
        return 0
    return len(_enc().encode(text))


class BudgetExceeded(RuntimeError):
    """Raised when a prompt or handoff exceeds its hard token cap."""


@dataclass(frozen=True)
class BudgetSpec:
    total: int = 2000
    handoff: int = 500


DEFAULT_BUDGET = BudgetSpec()


def enforce_agent_budget(
    system_prompt: str,
    handoff_text: str = "",
    spec: BudgetSpec = DEFAULT_BUDGET,
) -> tuple[int, int]:
    """Validate that (system_prompt + handoff_text) fits the agent budget.

    Returns (system_tokens, handoff_tokens). Raises BudgetExceeded if either
    the handoff cap or the total cap is violated.

    This is the gate every agent must pass before its prompt is sent. It runs
    locally (no network) and is cheap enough to run on every turn."""
    sys_tokens = count_tokens(system_prompt)
    handoff_tokens = count_tokens(handoff_text)
    total = sys_tokens + handoff_tokens

    if handoff_tokens > spec.handoff:
        raise BudgetExceeded(
            f"Handoff summary is {handoff_tokens} tokens, cap is {spec.handoff}."
        )
    if total > spec.total:
        raise BudgetExceeded(
            f"Agent prompt is {total} tokens (system={sys_tokens}, "
            f"handoff={handoff_tokens}); cap is {spec.total}."
        )
    return sys_tokens, handoff_tokens


def fits_handoff(text: str, spec: BudgetSpec = DEFAULT_BUDGET) -> bool:
    return count_tokens(text) <= spec.handoff
