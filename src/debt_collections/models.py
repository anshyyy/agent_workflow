"""Shared data contracts. These cross the workflow/activity boundary, so they
must be JSON-serializable (Pydantic v2)."""
from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


class BorrowerInput(BaseModel):
    """Initial input from the upstream system."""
    borrower_id: str
    name: str
    phone_e164: str
    balance_cents: int
    account_last4: str
    days_past_default: int
    locale: str = "en-US"


class Message(BaseModel):
    role: Literal["assistant", "user", "system"]
    content: str


class Transcript(BaseModel):
    """Chronological turn-by-turn log for one stage."""
    stage: Literal["assessment", "resolution", "final_notice"]
    messages: list[Message] = Field(default_factory=list)


class HandoffSummary(BaseModel):
    """A compressed, token-capped summary passed between stages.

    Five required fields. They map 1:1 to the brief: identity verification,
    financial situation, offers made, objections raised, emotional state.
    Keeping them as discrete fields (rather than a free-text blob) makes it
    cheap to detect drops at the boundary."""
    identity_verified: bool
    financial_summary: str
    offers_made: str
    objections_raised: str
    emotional_state: str
    free_form_notes: str = ""
    token_count: int = 0


AssessmentOutcome = Literal["situation_assessed", "no_response"]
ResolutionOutcome = Literal["deal_agreed", "no_deal", "no_answer"]
FinalNoticeOutcome = Literal["resolved", "no_resolution"]


class AssessmentResult(BaseModel):
    outcome: AssessmentOutcome
    transcript: Transcript
    handoff: Optional[HandoffSummary] = None


class ResolutionResult(BaseModel):
    outcome: ResolutionOutcome
    transcript: Transcript
    handoff: Optional[HandoffSummary] = None
    deal_terms: Optional[str] = None


class FinalNoticeResult(BaseModel):
    outcome: FinalNoticeOutcome
    transcript: Transcript


class VoiceCallCompleted(BaseModel):
    """Signal payload posted by the Vapi webhook when a call ends."""
    call_id: str
    outcome: ResolutionOutcome
    transcript: Transcript
    deal_terms: Optional[str] = None


class PipelineResult(BaseModel):
    borrower_id: str
    final_outcome: Literal[
        "deal_agreed",
        "resolved",
        "no_resolution",
        "flagged_for_legal",
    ]
    log: list[str] = Field(default_factory=list)
