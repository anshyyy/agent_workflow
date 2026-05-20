"""Cross-stage handoff summarizer.

Compresses prior-stage transcripts into a HandoffSummary that fits the
500-token handoff cap. The shape (five fixed slots + free-form notes) is
deliberate: it forces the model to address each load-bearing piece of
context rather than producing a vague paragraph.

The summarizer is also the layer responsible for the 'seamless handoff'
feel. Anything dropped here, the next agent will re-ask, and the borrower
will feel the seam. Anything bloated here, we burn budget we don't have.

We retry once on cap violation with a tighter request before falling back
to a hard-truncated version, so the workflow never deadlocks on a
verbose summary."""
from __future__ import annotations

import json
import logging
from typing import Optional

from openai import AsyncOpenAI

from debt_collections.budget import BudgetSpec, DEFAULT_BUDGET, count_tokens, fits_handoff
from debt_collections.config import SETTINGS
from debt_collections.models import HandoffSummary, Transcript

log = logging.getLogger(__name__)


_SUMMARIZER_SYSTEM = """You compress a debt collections call/chat transcript into a strict JSON object for the next agent.

You MUST output ONLY a JSON object with these exact keys:
  identity_verified    (boolean) - whether borrower confirmed identity with account info
  financial_summary    (string)  - income, expenses, hardship cause, ability to pay - terse
  offers_made          (string)  - any settlement / plan offered, with amounts and deadlines
  objections_raised    (string)  - borrower's stated reasons for not paying, in their words
  emotional_state      (string)  - one short phrase: e.g. "calm and cooperative", "agitated, defensive"
  free_form_notes      (string)  - anything else load-bearing for the NEXT stage. Keep tight.

Hard rules:
- Total JSON must be under {handoff_budget} tokens. Be ruthless. Drop pleasantries, repetition, filler.
- Preserve numbers exactly (balances, percentages, dates, phone last-4).
- Never invent. If a field is unknown, use "" or false.
- No prose outside the JSON object.
"""


_TIGHTER_INSTRUCTION = "Your previous output exceeded the {handoff_budget}-token cap. Re-emit the SAME JSON shape, but cut every field to the bare facts. Drop free_form_notes entirely if needed."


class SummarizerError(RuntimeError):
    pass


def _render_transcripts(transcripts: list[Transcript]) -> str:
    chunks = []
    for t in transcripts:
        chunks.append(f"=== {t.stage.upper()} ===")
        for m in t.messages:
            chunks.append(f"{m.role}: {m.content}")
    return "\n".join(chunks)


def _hard_truncate(summary: HandoffSummary, spec: BudgetSpec) -> HandoffSummary:
    """Fallback: deterministically shrink fields until under cap.

    Never expected to fire on healthy inputs; exists so the workflow can
    always make forward progress even if the model misbehaves."""
    summary = summary.model_copy(deep=True)
    summary.free_form_notes = ""
    while not fits_handoff(summary.model_dump_json(), spec):
        # Trim the longest non-empty field by 20% until under cap.
        fields = ["financial_summary", "offers_made", "objections_raised", "emotional_state"]
        longest = max(fields, key=lambda f: len(getattr(summary, f)))
        cur = getattr(summary, longest)
        if not cur:
            raise SummarizerError("Cannot fit handoff under cap even after truncation.")
        setattr(summary, longest, cur[: max(1, int(len(cur) * 0.8))])
    summary.token_count = count_tokens(summary.model_dump_json())
    return summary


def _parse(raw: str) -> HandoffSummary:
    """Extract and validate JSON from the model output."""
    raw = raw.strip()
    # Tolerate ```json fences.
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
        raw = raw.strip()
    data = json.loads(raw)
    return HandoffSummary(**data)


async def summarize(
    transcripts: list[Transcript],
    spec: BudgetSpec = DEFAULT_BUDGET,
    client: Optional[AsyncOpenAI] = None,
) -> HandoffSummary:
    """Produce a HandoffSummary guaranteed to fit the handoff cap."""
    client = client or AsyncOpenAI(api_key=SETTINGS.openai_api_key)
    rendered = _render_transcripts(transcripts)

    system = _SUMMARIZER_SYSTEM.format(handoff_budget=spec.handoff)

    async def call(extra_user: str = "") -> HandoffSummary:
        resp = await client.chat.completions.create(
            model=SETTINGS.summary_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": f"TRANSCRIPT:\n{rendered}\n\n{extra_user}".strip()},
            ],
            response_format={"type": "json_object"},
            temperature=0.0,
            max_tokens=spec.handoff + 64,  # small slack for JSON structure tokens
        )
        return _parse(resp.choices[0].message.content or "{}")

    summary = await call()
    raw_json = summary.model_dump_json()
    if not fits_handoff(raw_json, spec):
        log.warning("Summary over cap on first pass (%d tokens). Retrying tighter.",
                    count_tokens(raw_json))
        summary = await call(_TIGHTER_INSTRUCTION.format(handoff_budget=spec.handoff))
        raw_json = summary.model_dump_json()

    if not fits_handoff(raw_json, spec):
        log.warning("Summary still over cap after tighten. Hard-truncating.")
        summary = _hard_truncate(summary, spec)
    else:
        summary.token_count = count_tokens(raw_json)

    return summary
