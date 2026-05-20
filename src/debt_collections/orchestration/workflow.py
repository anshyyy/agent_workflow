"""CollectionsWorkflow.

Linear pipeline with outcome-based transitions.

  Assessment (chat)
        |
        | situation_assessed     no_response -> retry up to 3, then -> Resolution
        v
  Resolution (voice call)
        |
        | deal_agreed -> EXIT
        | no_deal | no_answer    -> Final Notice
        v
  Final Notice (chat)
        |
        | resolved -> EXIT
        | no_resolution -> flag for legal / write-off
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

from temporalio import workflow
from temporalio.common import RetryPolicy

# imports inside the workflow sandbox must avoid heavy/non-deterministic deps
with workflow.unsafe.imports_passed_through():
    from debt_collections.models import (
        AssessmentResult,
        BorrowerInput,
        FinalNoticeResult,
        HandoffSummary,
        Message,
        PipelineResult,
        ResolutionResult,
        Transcript,
        VoiceCallCompleted,
    )
    from debt_collections.orchestration.activities import (
        place_voice_call,
        run_assessment_turn,
        run_final_notice_turn,
        summarize_for_final_notice,
        summarize_for_voice,
    )


# Activity options ----------------------------------------------------------

_AGENT_TURN_OPTS = dict(
    start_to_close_timeout=timedelta(seconds=60),
    retry_policy=RetryPolicy(
        initial_interval=timedelta(seconds=1),
        maximum_attempts=3,
        non_retryable_error_types=["BudgetExceeded"],
    ),
)

_VOICE_PLACE_OPTS = dict(
    start_to_close_timeout=timedelta(seconds=30),
    retry_policy=RetryPolicy(maximum_attempts=2),
)

_SUMMARIZE_OPTS = dict(
    start_to_close_timeout=timedelta(seconds=45),
    retry_policy=RetryPolicy(maximum_attempts=3),
)

# How long Assessment waits for each borrower reply before considering it a
# no-response retry candidate. We retry the whole assessment loop up to 3
# times per the brief.
_USER_REPLY_TIMEOUT = timedelta(minutes=10)
_ASSESSMENT_MAX_ATTEMPTS = 3

# Final notice expiry window (per the brief: "hard expiry").
_FINAL_NOTICE_EXPIRY = timedelta(hours=72)

# Voice call resolution window: how long we wait for the Vapi webhook to
# signal completion. If we never hear back, we route to Final Notice.
_VOICE_CALL_TIMEOUT = timedelta(minutes=30)


@workflow.defn
class CollectionsWorkflow:
    """One workflow per borrower."""

    def __init__(self) -> None:
        # Chat turns are driven by external signals (`user_message`). We push
        # into a single buffer; each stage drains its own portion via a
        # consumed-pointer.
        self._inbox: list[str] = []
        self._consumed: int = 0
        self._voice_outcome: Optional[VoiceCallCompleted] = None
        self._log: list[str] = []
        # Current stage's transcript exposed via query so the chat runner can
        # render the agent's turns. Each stage swaps this when it starts.
        self._current: Transcript = Transcript(stage="assessment")
        self._current_stage: str = "assessment"

    # --- Signal handlers ---

    @workflow.signal
    def user_message(self, text: str) -> None:
        """Borrower's next chat message (from any stage)."""
        self._inbox.append(text)

    @workflow.signal
    def voice_call_completed(self, payload: dict) -> None:
        """Posted by the Vapi webhook when the call ends."""
        self._voice_outcome = VoiceCallCompleted(**payload)

    # --- Queries ---

    @workflow.query
    def pending_user_turns(self) -> int:
        return len(self._inbox) - self._consumed

    @workflow.query
    def event_log(self) -> list[str]:
        return list(self._log)

    @workflow.query
    def current_stage(self) -> str:
        return self._current_stage

    @workflow.query
    def transcript(self) -> dict:
        return self._current.model_dump()

    # --- Main run ---

    @workflow.run
    async def run(self, borrower: BorrowerInput) -> PipelineResult:
        self._log.append(f"workflow.start borrower={borrower.borrower_id}")

        assessment = await self._run_assessment_stage(borrower)
        self._log.append(f"assessment.done outcome={assessment.outcome}")

        # Per brief: if no_response after 3 retries, still progress to Resolution.
        handoff_v = await workflow.execute_activity(
            summarize_for_voice,
            args=[assessment.transcript],
            **_SUMMARIZE_OPTS,
        )
        self._log.append(f"handoff.voice tokens={handoff_v.token_count}")

        resolution = await self._run_resolution_stage(borrower, handoff_v)
        self._log.append(f"resolution.done outcome={resolution.outcome}")

        if resolution.outcome == "deal_agreed":
            self._log.append("exit.deal_agreed")
            return PipelineResult(
                borrower_id=borrower.borrower_id,
                final_outcome="deal_agreed",
                log=self._log,
            )

        handoff_f = await workflow.execute_activity(
            summarize_for_final_notice,
            args=[assessment.transcript, resolution.transcript],
            **_SUMMARIZE_OPTS,
        )
        self._log.append(f"handoff.final tokens={handoff_f.token_count}")

        final = await self._run_final_notice_stage(borrower, handoff_f)
        self._log.append(f"final_notice.done outcome={final.outcome}")

        if final.outcome == "resolved":
            return PipelineResult(
                borrower_id=borrower.borrower_id,
                final_outcome="resolved",
                log=self._log,
            )
        return PipelineResult(
            borrower_id=borrower.borrower_id,
            final_outcome="flagged_for_legal",
            log=self._log,
        )

    # --- Stage implementations ---

    async def _run_assessment_stage(self, borrower: BorrowerInput) -> AssessmentResult:
        """Drive Agent 1's chat loop. Retry up to 3 times on no_response."""
        self._current_stage = "assessment"
        for attempt in range(1, _ASSESSMENT_MAX_ATTEMPTS + 1):
            self._log.append(f"assessment.attempt={attempt}")
            transcript = Transcript(stage="assessment")
            self._current = transcript
            terminated, no_response = await self._chat_loop(
                borrower=borrower,
                transcript=transcript,
                turn_activity="assessment",
                handoff=None,
                terminator="ASSESSMENT_COMPLETE",
            )
            if terminated:
                return AssessmentResult(outcome="situation_assessed", transcript=transcript)
            if no_response and attempt < _ASSESSMENT_MAX_ATTEMPTS:
                # Loop body returned with no borrower reply within the window.
                # Retry: emit a fresh opening turn.
                self._log.append("assessment.no_response retry")
                continue
            # Final attempt's no_response: still progress.
            return AssessmentResult(outcome="no_response", transcript=transcript)

        # unreachable
        return AssessmentResult(outcome="no_response", transcript=transcript)

    async def _run_resolution_stage(
        self, borrower: BorrowerInput, handoff: HandoffSummary
    ) -> ResolutionResult:
        self._current_stage = "resolution"
        self._current = Transcript(stage="resolution")
        call_id = await workflow.execute_activity(
            place_voice_call,
            args=[borrower, handoff, workflow.info().workflow_id],
            **_VOICE_PLACE_OPTS,
        )
        self._log.append(f"resolution.call_placed id={call_id}")

        # Wait for the webhook signal, with a wall-clock cap.
        try:
            await workflow.wait_condition(
                lambda: self._voice_outcome is not None,
                timeout=_VOICE_CALL_TIMEOUT,
            )
        except TimeoutError:
            self._log.append("resolution.timeout")
            return ResolutionResult(
                outcome="no_answer",
                transcript=Transcript(stage="resolution"),
            )

        assert self._voice_outcome is not None
        self._current = self._voice_outcome.transcript
        return ResolutionResult(
            outcome=self._voice_outcome.outcome,
            transcript=self._voice_outcome.transcript,
            deal_terms=self._voice_outcome.deal_terms,
        )

    async def _run_final_notice_stage(
        self, borrower: BorrowerInput, handoff: HandoffSummary
    ) -> FinalNoticeResult:
        self._current_stage = "final_notice"
        transcript = Transcript(stage="final_notice")
        self._current = transcript
        # Opening message: agent speaks first, then we wait for the borrower
        # within the 72h expiry window. The agent terminates on ACCEPT/DECLINE.
        terminated, _ = await self._chat_loop(
            borrower=borrower,
            transcript=transcript,
            turn_activity="final_notice",
            handoff=handoff,
            terminator="FINAL_NOTICE_COMPLETE",
            reply_timeout=_FINAL_NOTICE_EXPIRY,
        )
        if not terminated:
            return FinalNoticeResult(outcome="no_resolution", transcript=transcript)
        last = transcript.messages[-1].content.upper()
        if "RESOLVED" in last:
            return FinalNoticeResult(outcome="resolved", transcript=transcript)
        return FinalNoticeResult(outcome="no_resolution", transcript=transcript)

    # --- Shared chat loop helper ---

    async def _chat_loop(
        self,
        *,
        borrower: BorrowerInput,
        transcript: Transcript,
        turn_activity: str,
        handoff: Optional[HandoffSummary],
        terminator: str,
        reply_timeout: timedelta = _USER_REPLY_TIMEOUT,
    ) -> tuple[bool, bool]:
        """Returns (terminated_cleanly, no_response_timeout)."""
        # Agent speaks first.
        next_msg = await self._agent_turn(turn_activity, borrower, handoff, transcript.messages)
        transcript.messages.append(Message(role="assistant", content=next_msg))
        if terminator in next_msg:
            return True, False

        while True:
            # Wait for borrower reply.
            try:
                await workflow.wait_condition(
                    lambda: len(self._inbox) > self._consumed,
                    timeout=reply_timeout,
                )
            except TimeoutError:
                return False, True

            user_text = self._inbox[self._consumed]
            self._consumed += 1
            transcript.messages.append(Message(role="user", content=user_text))

            next_msg = await self._agent_turn(turn_activity, borrower, handoff, transcript.messages)
            transcript.messages.append(Message(role="assistant", content=next_msg))
            if terminator in next_msg:
                return True, False

    async def _agent_turn(
        self,
        which: str,
        borrower: BorrowerInput,
        handoff: Optional[HandoffSummary],
        history: list[Message],
    ) -> str:
        if which == "assessment":
            return await workflow.execute_activity(
                run_assessment_turn,
                args=[borrower, history],
                **_AGENT_TURN_OPTS,
            )
        if which == "final_notice":
            assert handoff is not None
            return await workflow.execute_activity(
                run_final_notice_turn,
                args=[borrower, handoff, history],
                **_AGENT_TURN_OPTS,
            )
        raise ValueError(f"unknown agent turn type: {which}")
