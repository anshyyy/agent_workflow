"""Temporal worker. Hosts CollectionsWorkflow and its activities."""
from __future__ import annotations

import asyncio
import logging

from temporalio.client import Client
from temporalio.worker import Worker

from debt_collections.config import SETTINGS
from debt_collections.orchestration.activities import (
    place_voice_call,
    run_assessment_turn,
    run_final_notice_turn,
    summarize_for_final_notice,
    summarize_for_voice,
)
from debt_collections.orchestration.workflow import CollectionsWorkflow


async def run_worker() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    client = await Client.connect(
        SETTINGS.temporal_address,
        namespace=SETTINGS.temporal_namespace,
    )
    worker = Worker(
        client,
        task_queue=SETTINGS.temporal_task_queue,
        workflows=[CollectionsWorkflow],
        activities=[
            run_assessment_turn,
            run_final_notice_turn,
            summarize_for_voice,
            summarize_for_final_notice,
            place_voice_call,
        ],
    )
    logging.info("Worker started. task_queue=%s", SETTINGS.temporal_task_queue)
    await worker.run()


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
