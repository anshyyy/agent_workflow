"""FastAPI server that receives Vapi end-of-call-report events and
signals the originating Temporal workflow.

Run it with:  python -m debt_collections.voice.webhook
Point Vapi at:  ${VAPI_WEBHOOK_PUBLIC_URL}  (use ngrok for local dev)

The crucial mechanism: when we placed the call we set
metadata.workflow_id to the borrower's workflow id. We read that back here
to know which workflow to signal. No shared state, no DB."""
from __future__ import annotations

import logging
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from temporalio.client import Client

from debt_collections.config import SETTINGS
from debt_collections.models import (
    Message,
    ResolutionOutcome,
    Transcript,
    VoiceCallCompleted,
)

log = logging.getLogger(__name__)
app = FastAPI(title="Collections Voice Webhook")

_client: Client | None = None


async def _get_client() -> Client:
    global _client
    if _client is None:
        _client = await Client.connect(
            SETTINGS.temporal_address,
            namespace=SETTINGS.temporal_namespace,
        )
    return _client


def _extract_transcript(messages: list[dict[str, Any]]) -> Transcript:
    """Convert Vapi's `messages` array into our Transcript shape."""
    turns: list[Message] = []
    for m in messages or []:
        role = m.get("role")
        content = m.get("message") or m.get("content") or ""
        if role == "bot":
            role = "assistant"
        elif role == "user":
            role = "user"
        else:
            continue
        if content:
            turns.append(Message(role=role, content=content))
    return Transcript(stage="resolution", messages=turns)


def _normalize_outcome(raw: Any, ended_reason: str | None) -> ResolutionOutcome:
    if isinstance(raw, str) and raw in ("deal_agreed", "no_deal", "no_answer"):
        return raw  # type: ignore[return-value]
    # Heuristic fallback from Vapi's endedReason.
    if ended_reason and "no-answer" in ended_reason.lower():
        return "no_answer"
    return "no_deal"


@app.get("/healthz")
async def healthz():
    return {"ok": True}


@app.post("/vapi/webhook")
async def vapi_webhook(req: Request):
    payload = await req.json()
    message = payload.get("message") or payload  # Vapi nests under `message`.
    msg_type = message.get("type")

    # We only act on end-of-call. Live events (transcript-partial, function-call)
    # could be wired in for finer-grained workflow updates if needed.
    if msg_type not in ("end-of-call-report", "status-update"):
        return {"ignored": msg_type}

    if msg_type == "status-update":
        # Could signal workflow with intermediate status if desired. Skip for now.
        return {"ok": True}

    call = message.get("call") or {}
    metadata = call.get("metadata") or message.get("metadata") or {}
    workflow_id = metadata.get("workflow_id")
    if not workflow_id:
        log.error("end-of-call-report missing workflow_id in metadata: %s", metadata)
        raise HTTPException(status_code=400, detail="missing workflow_id metadata")

    call_id = call.get("id") or message.get("callId") or "unknown"
    transcript = _extract_transcript(message.get("messages") or message.get("artifact", {}).get("messages") or [])
    analysis = message.get("analysis") or {}
    structured = analysis.get("structuredData") or {}
    outcome = _normalize_outcome(structured.get("outcome"), message.get("endedReason"))
    deal_terms = structured.get("deal_terms") or None

    signal_payload = VoiceCallCompleted(
        call_id=call_id,
        outcome=outcome,
        transcript=transcript,
        deal_terms=deal_terms,
    )

    client = await _get_client()
    handle = client.get_workflow_handle(workflow_id)
    await handle.signal("voice_call_completed", signal_payload.model_dump())
    log.info("Signalled workflow_id=%s outcome=%s call_id=%s", workflow_id, outcome, call_id)
    return {"ok": True, "workflow_id": workflow_id, "outcome": outcome}


def main():
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(
        "debt_collections.voice.webhook:app",
        host=SETTINGS.webhook_host,
        port=SETTINGS.webhook_port,
        reload=False,
    )


if __name__ == "__main__":
    main()
