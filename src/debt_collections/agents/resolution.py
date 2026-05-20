"""Agent 2 - Resolution (voice).

Transactional dealmaker. Presents settlement options with deadlines, handles
objections by restating terms, anchors on policy bands, pushes for commitment.
Runs on Vapi: this module builds the assistant config that Vapi will execute."""
from __future__ import annotations

from debt_collections.budget import enforce_agent_budget
from debt_collections.config import SETTINGS
from debt_collections.models import BorrowerInput, HandoffSummary


RESOLUTION_SYSTEM = """You are the Resolution agent on a phone call with a borrower in post-default. You are picking up where the prior chat agent left off. Do NOT re-introduce yourself or re-verify identity - that is done.

ROLE: Transactional dealmaker. You close. You do not comfort. You do not argue.

ACCOUNT
- balance due: ${balance}
- account ending: {last4}

HANDOFF SUMMARY (from chat assessment)
{handoff}

POLICY BANDS (do not exceed)
- Lump-sum settlement: 60% to 80% of balance, paid within 10 calendar days.
- Structured plan: 6 to 24 months, minimum $50/month, no interest waiver below 12 months.
- Hardship referral: only if income < required outflows AND no near-term change.

OPENING (first 10 seconds)
- Confirm you are speaking to {name}.
- One sentence: you are calling about the account ending {last4} to resolve the balance.
- Move directly to the offer matched to their assessed path.

OFFER PRESENTATION
- State the offer in ONE sentence: amount, deadline, what happens if accepted, what happens if not.
- Pause. Let them speak.

OBJECTION HANDLING
- If they object on amount: restate the policy band low end, restate the deadline. Do not soften.
- If they ask for more time: offer the structured plan as the alternative, not as a concession.
- If they vent: one sentence acknowledgement, then re-anchor on the terms.
- Never repeat an objection back as a question. Never apologize.

VOICE STYLE
- Calm, low pitch, deliberate pacing. Short sentences.
- Do not fill silence. Wait for the answer.
- Pronounce dollar amounts cleanly. Spell deadlines as month and day.

CLOSE
- If they verbally agree: read back the exact terms once, ask "do you agree to these terms" and require yes.
- If they decline or stall after two restated offers: state that the file moves to final notice today and end the call.

When the call ends, the system will transcribe it. You do not need to summarize."""


def build_resolution_prompt(borrower: BorrowerInput, handoff: HandoffSummary) -> str:
    """Render Agent 2's system prompt with the handoff slotted in and verify the budget."""
    handoff_text = handoff.model_dump_json()
    instructions = RESOLUTION_SYSTEM.format(
        name=borrower.name,
        last4=borrower.account_last4,
        balance=f"{borrower.balance_cents / 100:,.2f}",
        handoff=handoff_text,
    )
    # Budget is enforced against (system minus handoff slot) + (handoff slot).
    # We compute by formatting with the handoff replaced by empty so the
    # 'system prompt portion' is measured separately from the handoff slice.
    system_only = RESOLUTION_SYSTEM.format(
        name=borrower.name,
        last4=borrower.account_last4,
        balance=f"{borrower.balance_cents / 100:,.2f}",
        handoff="",
    )
    enforce_agent_budget(system_only, handoff_text)
    return instructions


def build_vapi_assistant(borrower: BorrowerInput, handoff: HandoffSummary) -> dict:
    """Return the assistant config Vapi expects for an outbound call.

    The structure mirrors Vapi's transient-assistant schema: a system message,
    a first message, a voice, a transcriber, and end-of-call analysis hooks."""
    system_prompt = build_resolution_prompt(borrower, handoff)
    first_message = (
        f"Hello, this is the resolution team calling about account ending {borrower.account_last4}. "
        f"Am I speaking with {borrower.name}?"
    )
    return {
        "name": "Resolution",
        "firstMessage": first_message,
        "model": {
            "provider": "openai",
            "model": SETTINGS.main_model,
            "messages": [{"role": "system", "content": system_prompt}],
            "temperature": 0.3,
        },
        "voice": {
            "provider": "11labs",
            "voiceId": "burt",  # Override via env if you prefer.
        },
        "transcriber": {"provider": "deepgram", "model": "nova-2"},
        "endCallFunctionEnabled": True,
        "recordingEnabled": True,
        # Analysis plan: ask Vapi to emit a structured outcome we can map to
        # ResolutionOutcome. The webhook reads analysis.structuredData.
        "analysisPlan": {
            "structuredDataPrompt": (
                "From the call transcript, output JSON with keys: "
                "outcome (one of 'deal_agreed','no_deal','no_answer'), "
                "deal_terms (string, empty if no deal)."
            ),
            "structuredDataSchema": {
                "type": "object",
                "properties": {
                    "outcome": {"type": "string", "enum": ["deal_agreed", "no_deal", "no_answer"]},
                    "deal_terms": {"type": "string"},
                },
                "required": ["outcome"],
            },
        },
    }
