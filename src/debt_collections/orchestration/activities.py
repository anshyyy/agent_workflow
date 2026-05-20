"""Activities. All OpenAI / Vapi network I/O lives here so it runs outside
the workflow sandbox and benefits from Temporal's retry semantics."""
from __future__ import annotations

import asyncio
import logging
from typing import Optional

from agents import Runner
from temporalio import activity

from debt_collections.agents.assessment import build_assessment_agent
from debt_collections.agents.final_notice import build_final_notice_agent
from debt_collections.agents.resolution import build_vapi_assistant
from debt_collections.handoff.summarizer import summarize
from debt_collections.models import (
    AssessmentResult,
    BorrowerInput,
    FinalNoticeResult,
    HandoffSummary,
    Message,
    Transcript,
)
from debt_collections.voice.vapi_client import place_outbound_call

log = logging.getLogger(__name__)


# --- Chat agent turn loop ---
# A "chat turn" in this scaffold is driven by a borrower-input queue. For
# production the workflow signals each user turn from the channel front-end.
# For local dev, the chat runner CLI signals turns. Either way, this activity
# represents a single round-trip: agent generates next message given history.

@activity.defn
async def run_assessment_turn(
    borrower: BorrowerInput,
    history: list[Message],
) -> str:
    """One agent turn. Given prior history, return next assistant message.

    The workflow decides when to stop (on ASSESSMENT_COMPLETE: ...)."""
    agent = build_assessment_agent(borrower)
    input_items = [{"role": m.role, "content": m.content} for m in history]
    # Empty history -> agent emits the opening question.
    if not input_items:
        input_items = [{"role": "user", "content": "Begin the assessment."}]
    result = await Runner.run(agent, input=input_items)
    return str(result.final_output)


@activity.defn
async def run_final_notice_turn(
    borrower: BorrowerInput,
    handoff: HandoffSummary,
    history: list[Message],
) -> str:
    agent = build_final_notice_agent(borrower, handoff)
    input_items = [{"role": m.role, "content": m.content} for m in history]
    if not input_items:
        input_items = [{"role": "user", "content": "Send the final notice now."}]
    result = await Runner.run(agent, input=input_items)
    return str(result.final_output)


# --- Handoff summarization ---

@activity.defn
async def summarize_for_voice(transcript: Transcript) -> HandoffSummary:
    return await summarize([transcript])


@activity.defn
async def summarize_for_final_notice(
    assessment_transcript: Transcript,
    voice_transcript: Transcript,
) -> HandoffSummary:
    return await summarize([assessment_transcript, voice_transcript])


# --- Voice call placement ---

@activity.defn
async def place_voice_call(
    borrower: BorrowerInput,
    handoff: HandoffSummary,
    workflow_id: str,
) -> str:
    """Place the Vapi call. Returns call_id. The webhook will signal the
    workflow when the call ends."""
    assistant = build_vapi_assistant(borrower, handoff)
    call_id = await place_outbound_call(
        phone_e164=borrower.phone_e164,
        assistant=assistant,
        metadata={"workflow_id": workflow_id, "borrower_id": borrower.borrower_id},
    )
    return call_id
