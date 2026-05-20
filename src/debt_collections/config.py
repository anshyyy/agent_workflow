"""Environment-driven configuration. Loaded once at process start."""
from __future__ import annotations

import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


def _int(name: str, default: int) -> int:
    v = os.getenv(name)
    return int(v) if v else default


@dataclass(frozen=True)
class Settings:
    openai_api_key: str
    main_model: str
    summary_model: str

    temporal_address: str
    temporal_namespace: str
    temporal_task_queue: str

    vapi_api_key: str
    vapi_phone_number_id: str
    vapi_webhook_public_url: str

    webhook_host: str
    webhook_port: int

    agent_total_token_budget: int
    handoff_token_budget: int


def load_settings() -> Settings:
    return Settings(
        openai_api_key=os.environ.get("OPENAI_API_KEY", ""),
        main_model=os.environ.get("OPENAI_MAIN_MODEL", "gpt-4o-mini"),
        summary_model=os.environ.get("OPENAI_SUMMARY_MODEL", "gpt-4o-mini"),
        temporal_address=os.environ.get("TEMPORAL_ADDRESS", "localhost:7233"),
        temporal_namespace=os.environ.get("TEMPORAL_NAMESPACE", "default"),
        temporal_task_queue=os.environ.get("TEMPORAL_TASK_QUEUE", "collections-tq"),
        vapi_api_key=os.environ.get("VAPI_API_KEY", ""),
        vapi_phone_number_id=os.environ.get("VAPI_PHONE_NUMBER_ID", ""),
        vapi_webhook_public_url=os.environ.get("VAPI_WEBHOOK_PUBLIC_URL", ""),
        webhook_host=os.environ.get("WEBHOOK_HOST", "0.0.0.0"),
        webhook_port=_int("WEBHOOK_PORT", 8080),
        agent_total_token_budget=_int("AGENT_TOTAL_TOKEN_BUDGET", 2000),
        handoff_token_budget=_int("HANDOFF_TOKEN_BUDGET", 500),
    )


SETTINGS = load_settings()
