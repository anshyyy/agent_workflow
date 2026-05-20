PY = python3
VENV = .venv

.PHONY: install temporal worker webhook start chat test clean

install:
	$(PY) -m venv $(VENV)
	$(VENV)/bin/pip install -U pip
	$(VENV)/bin/pip install -e ".[dev]"

temporal:
	temporal server start-dev --ui-port 8233

worker:
	$(VENV)/bin/python -m debt_collections.orchestration.worker

webhook:
	$(VENV)/bin/python -m debt_collections.voice.webhook

# Start a borrower workflow. Override fields via env, e.g.:
#   make start BORROWER_ID=B-001 BORROWER_NAME="Jane Doe" BORROWER_PHONE=+15551234567 BALANCE=4820.50 ACCOUNT_LAST4=8842
start:
	$(VENV)/bin/python -m debt_collections.orchestration.starter

# Drive an interactive chat with the agent currently expecting input.
#   make chat BORROWER_ID=B-001
chat:
	$(VENV)/bin/python -m debt_collections.chat.runner

test:
	$(VENV)/bin/pytest -q

clean:
	rm -rf $(VENV) dist build *.egg-info .pytest_cache
	find . -type d -name __pycache__ -exec rm -rf {} +
