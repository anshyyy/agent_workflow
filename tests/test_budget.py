import pytest
from debt_collections.budget import (
    BudgetExceeded,
    BudgetSpec,
    count_tokens,
    enforce_agent_budget,
    fits_handoff,
)


def test_count_tokens_empty():
    assert count_tokens("") == 0


def test_under_budget_passes():
    sys_p = "You are an agent."
    handoff = "Borrower verified. Owes $4820."
    sys_t, hand_t = enforce_agent_budget(sys_p, handoff)
    assert sys_t > 0 and hand_t > 0


def test_handoff_over_cap_raises():
    handoff = "x " * 1000  # ~500+ tokens worth
    with pytest.raises(BudgetExceeded, match="Handoff"):
        enforce_agent_budget("short prompt", handoff)


def test_total_over_cap_raises():
    big_sys = "word " * 2200  # > 2000 tokens
    with pytest.raises(BudgetExceeded, match="Agent prompt"):
        enforce_agent_budget(big_sys, "")


def test_custom_spec_respected():
    spec = BudgetSpec(total=50, handoff=10)
    with pytest.raises(BudgetExceeded):
        enforce_agent_budget("ok", "word " * 20, spec=spec)


def test_fits_handoff():
    assert fits_handoff("short")
    assert not fits_handoff("word " * 1000)
