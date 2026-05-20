"""Policy bands for the Resolution agent.

These are the *only* settlement / plan / hardship terms the voice agent is
allowed to offer. They are deliberately defined as data, not strings, so
they can be unit-tested, versioned, and rendered into prompts consistently.

In production these would come from a configuration service driven by
legal/compliance. For the scaffold they live here.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SettlementBand:
    floor_pct: int           # lowest acceptable lump-sum settlement, % of balance
    ceiling_pct: int         # highest the agent should anchor at
    payment_window_days: int # borrower must pay within this many calendar days


@dataclass(frozen=True)
class PaymentPlanBand:
    min_months: int
    max_months: int
    min_monthly_usd: int
    no_interest_waiver_below_months: int  # below this, no interest waiver


@dataclass(frozen=True)
class HardshipRule:
    description: str


@dataclass(frozen=True)
class PolicyBands:
    settlement: SettlementBand
    payment_plan: PaymentPlanBand
    hardship: HardshipRule

    def render_block(self) -> str:
        s = self.settlement
        p = self.payment_plan
        return (
            f"- Lump-sum settlement: {s.floor_pct}% to {s.ceiling_pct}% of balance, "
            f"paid within {s.payment_window_days} calendar days.\n"
            f"- Structured plan: {p.min_months} to {p.max_months} months, "
            f"minimum ${p.min_monthly_usd}/month, no interest waiver below "
            f"{p.no_interest_waiver_below_months} months.\n"
            f"- Hardship referral: {self.hardship.description}"
        )


DEFAULT_POLICY = PolicyBands(
    settlement=SettlementBand(floor_pct=60, ceiling_pct=80, payment_window_days=10),
    payment_plan=PaymentPlanBand(
        min_months=6, max_months=24, min_monthly_usd=50, no_interest_waiver_below_months=12,
    ),
    hardship=HardshipRule(
        description=(
            "only if documented monthly income is below required outflows AND "
            "the borrower reports no near-term change (new job, settlement, lump sum)."
        ),
    ),
)
