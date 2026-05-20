"""Vapi outbound-call helper.

Places an outbound call with the Resolution agent's prompt and metadata that
ties the call back to the originating Temporal workflow run."""
from __future__ import annotations

import logging
from typing import Any

import httpx

from debt_collections.config import SETTINGS

log = logging.getLogger(__name__)

_VAPI_BASE = "https://api.vapi.ai"


class VapiCallError(RuntimeError):
    pass


async def place_outbound_call(
    *,
    phone_e164: str,
    assistant: dict[str, Any],
    metadata: dict[str, Any],
) -> str:
    """Create an outbound call and return Vapi's call id.

    `metadata` is round-tripped on webhook events so we can map back to the
    Temporal workflow that initiated the call (no DB lookup needed)."""
    if not SETTINGS.vapi_api_key or not SETTINGS.vapi_phone_number_id:
        raise VapiCallError("VAPI_API_KEY and VAPI_PHONE_NUMBER_ID must be set.")

    payload = {
        "phoneNumberId": SETTINGS.vapi_phone_number_id,
        "customer": {"number": phone_e164},
        "assistant": assistant,
        "metadata": metadata,
    }
    headers = {
        "Authorization": f"Bearer {SETTINGS.vapi_api_key}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=30) as http:
        r = await http.post(f"{_VAPI_BASE}/call", json=payload, headers=headers)
        if r.status_code >= 300:
            raise VapiCallError(f"Vapi call create failed: {r.status_code} {r.text}")
        data = r.json()
        call_id = data.get("id")
        if not call_id:
            raise VapiCallError(f"Vapi response missing call id: {data}")
        log.info("Vapi call placed: id=%s metadata=%s", call_id, metadata)
        return call_id
