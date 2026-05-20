"""Workflow starter CLI.

Reads borrower fields from environment vars and kicks off a new
CollectionsWorkflow run. Prints the workflow id."""
from __future__ import annotations

import asyncio
import os
import sys
import uuid

from temporalio.client import Client

from debt_collections.config import SETTINGS
from debt_collections.models import BorrowerInput
from debt_collections.orchestration.workflow import CollectionsWorkflow


def _borrower_from_env() -> BorrowerInput:
    bid = os.environ.get("BORROWER_ID") or f"B-{uuid.uuid4().hex[:8]}"
    return BorrowerInput(
        borrower_id=bid,
        name=os.environ.get("BORROWER_NAME", "Jane Doe"),
        phone_e164=os.environ.get("BORROWER_PHONE", "+15555550123"),
        balance_cents=int(float(os.environ.get("BALANCE", "4820.50")) * 100),
        account_last4=os.environ.get("ACCOUNT_LAST4", "8842"),
        days_past_default=int(os.environ.get("DAYS_PAST", "47")),
    )


async def start() -> str:
    borrower = _borrower_from_env()
    client = await Client.connect(SETTINGS.temporal_address, namespace=SETTINGS.temporal_namespace)
    workflow_id = f"collections-{borrower.borrower_id}"
    handle = await client.start_workflow(
        CollectionsWorkflow.run,
        borrower,
        id=workflow_id,
        task_queue=SETTINGS.temporal_task_queue,
    )
    print(f"started workflow_id={handle.id} run_id={handle.first_execution_run_id}")
    return handle.id


def main() -> None:
    try:
        asyncio.run(start())
    except Exception as e:
        print(f"failed: {e}", file=sys.stderr)
        raise


if __name__ == "__main__":
    main()
