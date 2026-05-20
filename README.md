# Post-Default Collections — 3-Agent Pipeline

Three specialized agents (two chat, one voice) orchestrated by Temporal into a single, seamless borrower experience.

```
Borrower defaults
       │
       ▼
┌──────────────────┐    no_response (≤3)    ┌──────────────────┐
│ Assessment (chat)│ ─────────────────────▶ │ Resolution (voice)│
│ Agent 1 — facts  │   situation_assessed   │ Agent 2 — deal    │
└──────────────────┘ ─────────────────────▶ └──────────────────┘
                                              │ deal_agreed → EXIT
                                              │ no_deal / no_answer
                                              ▼
                                            ┌──────────────────┐
                                            │ Final Notice (chat)│
                                            │ Agent 3 — closer  │
                                            └──────────────────┘
                                              │ resolved → EXIT
                                              │ no_resolution → flagged
```

## Layout

```
src/collections/
  config.py            # env-driven settings, hard caps live here
  budget.py            # tiktoken-based BudgetGuard — 2000 total, 500 handoff
  models.py            # pydantic contracts crossing workflow/activity boundary
  agents/
    assessment.py      # Agent 1 — chat — OpenAI Agents SDK
    resolution.py      # Agent 2 — voice — Vapi assistant config
    final_notice.py    # Agent 3 — chat — OpenAI Agents SDK
  handoff/
    summarizer.py      # LLM-based, capped & retried, hard-truncate fallback
  voice/
    vapi_client.py     # outbound call placement
    webhook.py         # FastAPI receiver that signals the workflow
  orchestration/
    workflow.py        # CollectionsWorkflow — linear pipeline + signal-driven voice
    activities.py      # all OpenAI/Vapi I/O lives here
    worker.py          # Temporal worker
    starter.py         # CLI: start a borrower workflow
  chat/
    runner.py          # CLI: drive the chat loop as the borrower
tests/
  test_budget.py
```

## Architecture decisions

### Cross-modal handoff

The borrower must feel one continuous experience. Approach:

1. **Each stage produces a `Transcript`** — chronological list of `{role, content}` turns.
2. **Between stages, a summarizer activity** (`summarize_for_voice`, `summarize_for_final_notice`) compresses prior transcripts into a `HandoffSummary` with five required fields: identity_verified, financial_summary, offers_made, objections_raised, emotional_state. Discrete fields beat free text — easy to detect drops at the boundary.
3. **Chat → voice**: the workflow places the Vapi call with the summary embedded in the assistant's system prompt. Agent 2 opens with `"calling about account ending {last4}, am I speaking with {name}"` — no re-introduction, no re-verification.
4. **Voice → chat**: Vapi POSTs `end-of-call-report` to our webhook (`/vapi/webhook`). The webhook normalizes the transcript and Signals the workflow with `voice_call_completed`. The workflow then runs the summarizer over the combined chat+voice transcript and hands it to Agent 3.
5. **Workflow identity round-trip**: we put `workflow_id` into Vapi's `metadata` when placing the call. Vapi echoes it back on every webhook, so the webhook signals the correct workflow with no DB lookup.

### Budget enforcement — load-bearing, not aspirational

`src/collections/budget.py`:

- `enforce_agent_budget(system, handoff)` counts tokens with tiktoken (`cl100k_base`).
- Raises `BudgetExceeded` if `handoff_tokens > 500` OR `system + handoff > 2000`.
- Called inside each agent's builder (`build_assessment_agent`, `build_resolution_prompt`, `build_final_notice_agent`) at construction. There is no path that bypasses it.
- The summarizer also calls `fits_handoff()` on its output and either retries with a tighter instruction or hard-truncates field-by-field as a last resort.
- The workflow marks `BudgetExceeded` as **non-retryable** in `RetryPolicy.non_retryable_error_types` — a budget bust is a code bug, not a flake.

### Why Temporal

- **State persistence**: chat is multi-turn over arbitrary wall-clock time. Temporal stores the conversation state durably across restarts.
- **Signal-driven voice handoff**: `voice_call_completed` is a natural signal pattern. The workflow `await`s the signal with a timeout; the webhook fires it.
- **Per-stage retry policies**: Assessment retries up to 3 on no_response (per brief), Vapi call placement retries 2x on transient failure, summarizer retries 3x.
- **One workflow per borrower**, id = `collections-{borrower_id}`, makes cross-process correlation (webhook → workflow) trivial.

### Where the self-learning loop will plug in

Not built in this pass. The hooks are in place:

- `Transcript` is the unit of evidence. After a workflow completes, an evaluator activity can score it.
- Each agent's system prompt lives in a single Python constant — versioned and swappable.
- A separate `simulation` workflow (next pass) will pair a synthetic-borrower agent against the production prompts under the same budget caps, and a separate `eval` activity will score outcomes. The brief's $20 total cost cap implies cheap models (`gpt-4o-mini`) for the inner loop and tight sampling.

## Run it

### 1. Install

```bash
cd /Applications/Anshuman/project/agent_workflow
cp .env.example .env
# fill in OPENAI_API_KEY, VAPI_API_KEY, VAPI_PHONE_NUMBER_ID, VAPI_WEBHOOK_PUBLIC_URL
make install
```

### 2. Start the dev infra (each in its own terminal)

```bash
make temporal       # Temporal dev server (UI at http://localhost:8233)
make worker         # workflow + activity worker
make webhook        # FastAPI receiver on $WEBHOOK_PORT
```

For the webhook to receive Vapi events from the internet, expose port 8080 (e.g. `ngrok http 8080`) and paste the public HTTPS URL + `/vapi/webhook` into the Vapi assistant or your env's `VAPI_WEBHOOK_PUBLIC_URL`.

### 3. Start a borrower run

```bash
BORROWER_ID=B-001 \
BORROWER_NAME="Jane Doe" \
BORROWER_PHONE="+15551234567" \
BALANCE=4820.50 \
ACCOUNT_LAST4=8842 \
DAYS_PAST=47 \
make start
```

### 4. Play the borrower

```bash
BORROWER_ID=B-001 make chat
```

The runner polls the workflow's `transcript` query and prints each new agent turn. Type a reply and hit Enter to signal `user_message`. When the workflow reaches the voice stage, Vapi will dial `BORROWER_PHONE`; the webhook signals the workflow when the call ends; the chat runner resumes for Final Notice.

### Tests

```bash
make test
```

Currently covers budget enforcement. Workflow tests with Temporal's time-skipping harness come with the self-learning pass.

## Important caveats

- The OpenAI Agents SDK (`openai-agents`) is the runtime for the two chat agents; the voice agent is a Vapi-hosted assistant whose model+prompt are configured by `build_vapi_assistant`. The Vapi side runs OpenAI under the hood, so the same 2000-token cap applies to its system message and is enforced before the call is placed.
- The webhook reads `analysis.structuredData` from Vapi's end-of-call-report to extract `{outcome, deal_terms}`. The Vapi assistant config in `agents/resolution.py` defines that schema. If you swap voice providers, swap both pieces.
- `BORROWER_PHONE` must be E.164 (`+1...`). The starter currently does no validation; the workflow will fail at Vapi.
