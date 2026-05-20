"""Interactive chat runner.

Talks to the running CollectionsWorkflow over Temporal signals/queries.
You play the borrower. The workflow drives the chat agent (Assessment or
Final Notice depending on stage); this runner prints each new agent turn
and lets you reply.

Usage:
  BORROWER_ID=B-001 make chat

Polling: the workflow exposes `transcript` and `current_stage` as queries.
We poll every 800ms and render any new turns. Production would receive
agent turns via a push channel (websocket, webhook), but for local dev
polling is the simplest seam.
"""
from __future__ import annotations

import asyncio
import os
import sys

from temporalio.client import Client, WorkflowHandle

from debt_collections.config import SETTINGS


HELP = """Commands:
  <text>      send borrower reply
  /log        print the workflow event log
  /quit       exit (workflow keeps running)
"""

POLL_INTERVAL = 0.8  # seconds


async def _read_line() -> str:
    return await asyncio.get_event_loop().run_in_executor(None, sys.stdin.readline)


async def _poll_and_render(handle: WorkflowHandle, state: dict) -> None:
    """Background task that prints new agent/user turns as they appear."""
    last_stage: str | None = None
    last_len = 0
    while not state["stop"]:
        try:
            stage = await handle.query("current_stage")
            tr = await handle.query("transcript")
        except Exception:
            await asyncio.sleep(POLL_INTERVAL)
            continue
        msgs = tr.get("messages") or []
        if stage != last_stage:
            print(f"\n--- stage: {stage} ---")
            last_stage = stage
            last_len = 0
        for m in msgs[last_len:]:
            role = m.get("role")
            content = m.get("content", "")
            if role == "assistant":
                print(f"\nAGENT> {content}\n")
            else:
                # echo our own messages for clarity
                print(f"YOU  > {content}")
        last_len = len(msgs)
        await asyncio.sleep(POLL_INTERVAL)


async def run() -> None:
    bid = os.environ.get("BORROWER_ID")
    if not bid:
        print("BORROWER_ID env var is required", file=sys.stderr)
        sys.exit(2)
    workflow_id = f"collections-{bid}"

    client = await Client.connect(SETTINGS.temporal_address, namespace=SETTINGS.temporal_namespace)
    handle = client.get_workflow_handle(workflow_id)

    print(f"connected to workflow_id={workflow_id}")
    print(HELP)

    state = {"stop": False}
    poller = asyncio.create_task(_poll_and_render(handle, state))

    try:
        while True:
            line = (await _read_line()).rstrip("\n")
            if line == "":
                continue
            if line == "/quit":
                break
            if line == "/log":
                log = await handle.query("event_log")
                for entry in log:
                    print(f"  {entry}")
                continue
            await handle.signal("user_message", line)
    finally:
        state["stop"] = True
        poller.cancel()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
