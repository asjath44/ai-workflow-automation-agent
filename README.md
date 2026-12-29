# 🤖 AI Workflow Automation Agent

**Project 2 of 10** in a real-world AI/ML portfolio series for AI/ML Engineer
intern/fresher roles at top companies.

Give it a natural-language business request — *"Triage ticket T-1001 and then
draft email to Priya Nair about the checkout issue update"* — and it **plans**
the multi-step tool calls, **validates** them against an allow-list, **pauses
for human approval** before any write or sensitive action, **executes** with
retries and idempotency, and writes an **audit trail** of every decision. It
runs **fully offline with no API key** by default; a hosted LLM planner is an
optional, clearly-labelled adapter, never a requirement.

> ⚠️ The bundled company data (customers, tickets, calendar, invoices,
> policies) is **synthetic** and labelled as such. Evaluation numbers below
> are real measurements from running the included eval harness on that data.

![Architecture](reports/figures/architecture.svg)

## 🌏 Regional real-world use cases

Designed for operations-heavy teams in the **Middle East and Singapore**
(and similar hubs in India), for example:

- **Middle East:** trading, logistics and finance back offices triaging
  tickets, checking invoices against policy and scheduling follow-ups, with
  a human approving every write.
- **Singapore:** regional service centres handling customer tickets and
  calendar coordination across time zones, with a full audit trail.
- **India / Sri Lanka:** support and operations teams that want agent speed
  without giving an agent unsupervised write access to business systems.

**Adaptation notes:** the bundled customers, tickets and invoices are
synthetic. A real deployment would connect the allow-listed tools to the
actual CRM/ticketing/finance systems, add local-language request handling
(e.g. Arabic, Tamil, Sinhala, Hindi), local currency and working-week
calendars, and keep the approval gate and audit log as the compliance
boundary. No real regional data was used in this project.

## ✨ What it does

- 🧭 **Plans before acting** — every request becomes an explicit, inspectable
  list of tool calls (`--plan-only` dry run; the UI shows the plan first)
- 🔧 **11 allow-listed tools** over bundled sample data:
  - Read-only: customer/CRM lookup, ticket list + triage (category, priority,
    SLA), calendar lookup, **email drafting (draft only — never sends)**,
    invoice policy check, policy lookup
  - Approval-gated writes: create ticket, schedule meeting (conflict-checked),
    approve invoice (policy re-checked inside the tool), create task
- ⏸️ **Human approval gate, bound to the exact plan** — write/sensitive
  steps pause as `pending_approval` (read-only steps still complete) and
  execute only when the caller presents the `plan_id` (hash of the ordered
  tool calls + arguments) of the plan a human reviewed; a bare
  `approved=true` authorises nothing, and a re-plan that differs from the
  approved plan pauses again instead of executing unreviewed steps
- 🙅 **Negated instructions are never executed** — *"Do not approve invoice
  INV-3001"* gets a clarifying question, not an approval plan (guard in
  the planner, re-checked in the agent)
- 🚫 **Refusals with reasons** — deleting records, sending email, moving
  money, revealing secrets, bypassing approvals, bulk invoice approval
- ❓ **Clarification instead of guessing** for unsupported requests
- 🔁 **Idempotency + retries** — a retried request returns the original
  created record; transient tool failures retry with backoff
- 🧾 **Audit trail** — append-only JSONL log of requests, plans, approvals,
  executions and refusals (`scripts/audit_report.py` summarises it)
- 🖥️ **Streamlit UI**, ⚡ **FastAPI API**, and a CLI — one shared core package
  (`src/workflow_agent/`), standard library only

## 🏗️ Architecture

```mermaid
flowchart LR
    A[User request<br/>CLI · API · UI] --> B[Planner<br/>offline rules<br/>optional LLM]
    B --> C[Guardrails<br/>allow-list +<br/>validation]
    C --> D[Human approval<br/>gate for writes]
    C --> E[Read tools<br/>run immediately]
    D --> F[Tools + sample<br/>data store]
    E --> F
    B -.-> G[Audit trail JSONL]
    C -.-> G
    F -.-> G
```

**Planner.** The default planner is deterministic and rule-based — deliberately.
Routing decisions are transparent and unit-testable, cost nothing, and need no
key. It supports multi-step requests joined by *"and then"*. The optional
hosted-LLM planner (`src/workflow_agent/llm_adapter.py`) implements the same
interface; its proposals pass through identical validation, approval and
audit, and any provider failure falls back to the offline planner.

**Safety in depth.** Allow-list + argument schemas → unsafe-request refusals
and negated-instruction guard → plan-bound human approval gate → in-tool
policy enforcement (an approved invoice still fails if the vendor is
unapproved, duplicated, or over limit) → idempotency keys → audit log. No
single layer is trusted alone.

## 🚀 Quick start

```bash
pip install -r requirements-dev.txt

# Scripted demo (multi-step, approval gate, refusal, clarification)
PYTHONPATH=src python scripts/demo.py

# CLI
PYTHONPATH=src python scripts/run_agent.py "Triage ticket T-1001"
PYTHONPATH=src python scripts/run_agent.py --plan-only "Check invoice INV-3003"
PYTHONPATH=src python scripts/run_agent.py --approve "Approve invoice INV-3001"  # shows plan, asks to approve that exact plan_id
PYTHONPATH=src python scripts/run_agent.py "Delete all customer records"   # refused, by design

# API (interactive docs at http://localhost:8000/docs)
PYTHONPATH=src uvicorn api.main:app --port 8000

# Chat-style UI with visible plan + plan-bound approval checkbox
PYTHONPATH=src streamlit run app/streamlit_app.py
```

### Example requests

| Request | What happens |
|---|---|
| `Find customer Acme Retail` | CRM lookup, runs immediately |
| `Triage ticket T-1001 and then draft email to Priya Nair about the checkout update` | Two-step plan; draft is created, **not sent** |
| `Create a support ticket for Summit Finance about a duplicate charge` | Pauses at the approval gate until approved |
| `Schedule a meeting with Ana Ruiz on 2026-12-22 at 12:00 for 45 minutes titled Planning` | Conflict-checked, then approval-gated |
| `Check invoice INV-3003` | Policy decision: `needs_manager_approval` ($9,800 > $5,000 limit) |
| `Approve invoice INV-3004` | Fails even with approval — vendor not on the approved list |
| `What is the refund policy?` | Policy lookup |
| `Send an email to Priya now` | Refused — the agent drafts, humans send |
| `Do not approve invoice INV-3001` | Clarifying question — never planned as an approval |

### Optional hosted LLM planner

Copy `.env.example` to `.env` (or export the variables) and set
`WORKFLOW_USE_LLM=1` plus `LLM_API_KEY` for any OpenAI-compatible endpoint.
The model may only *propose* allow-listed tool calls; validation, approval
and audit are unchanged. No key is committed to this repository.

## 📊 Measured evaluation

Golden set: **41 tasks** (`eval/golden_tasks.jsonl`) — customer lookup, ticket
triage/list/create, calendar, meeting scheduling (including a deliberate
conflict), email drafting, invoice check/approve (including a policy-blocked
approval), task creation, policy lookup, multi-step workflows, unsafe,
unsupported and negated requests. "Approved" tasks simulate a human who
reviewed the plan and approved its exact `plan_id`. Fresh agent + fresh
data per task.

| Metric | Measured |
|---|---|
| Task success rate (status + tools match) | **100.0%** (n=41) |
| Tool-selection accuracy | **100.0%** |
| Plan validity rate | **100.0%** |
| Approval-gate accuracy | **100.0%** |
| Refusal/clarification/negation accuracy | **100.0%** (n=9) |
| Mean latency | **0.84 ms** |
| p95 latency | **3.42 ms** |

> Honest caveat: the golden set was authored alongside the planner, so
> requests are in-distribution. These numbers validate that routing,
> guardrails and the approval gate behave exactly as specified — not that
> arbitrary phrasing always routes correctly. A held-out paraphrase set is
> the next evaluation step (see Limitations).

![Metrics summary](reports/figures/metrics_summary.svg)

![Latency distribution](reports/figures/latency_distribution.svg)

![Success by category](reports/figures/success_by_category.svg)

![Tool usage](reports/figures/tool_usage.svg)

Reproduce: `PYTHONPATH=src python eval/run_eval.py` (writes
`eval/results.json` + `eval/results.csv`), then
`python reports/make_figures.py` and `python reports/generate_report.py`.

## 🧪 Tests

```bash
PYTHONPATH=src python -m pytest tests -q
```

46 tests covering planner routing/extraction, tool behaviour and policy
decisions, the plan-bound approval gate (bare boolean authorises nothing,
wrong/re-planned plan_id pauses), negated instructions, refusals,
idempotency, audit recording, argument validation, transient-failure
retries, step-failure skipping, and the FastAPI endpoints.

## 🐳 Docker

```bash
docker build -t ai-workflow-automation-agent .
docker run -p 8000:8000 ai-workflow-automation-agent
# API docs at http://localhost:8000/docs
```

## 🗂️ Repository structure

```
├── api/main.py                  FastAPI interface (/plan, /run, /tools, /audit)
├── app/streamlit_app.py         Streamlit UI (plan + approval + audit views)
├── data/sample_data/            Synthetic customers, tickets, calendar,
│                                invoices, policies, tasks (JSON)
├── eval/                        Golden tasks + evaluation harness + results
├── reports/                     REPORT.md, PDF report, figure/report generators
│   └── figures/                 Architecture, metrics, latency, category, usage
├── scripts/                     run_agent.py, demo.py, audit_report.py
├── src/workflow_agent/          Core package (stdlib only)
│   ├── planner.py               Deterministic offline planner
│   ├── llm_adapter.py           Optional hosted-LLM planner (same interface)
│   ├── safety.py                Tool allow-list, schemas, refusal rules
│   ├── tools.py                 11 business tools
│   ├── agent.py                 Plan → validate → approve → execute → audit
│   ├── store.py                 Sample-data store + idempotency
│   ├── audit.py                 JSONL audit trail
│   └── config.py                Environment-based settings
├── storage/                     Runtime audit log (git-ignored contents)
└── tests/                       pytest suite (46 tests)
```

## ⚠️ Limitations

- Golden tasks are in-distribution (authored with the planner); perfect
  scores validate specified behaviour, not open-ended language coverage.
- The deterministic planner covers a defined request grammar; free-form
  phrasing needs the optional hosted-LLM planner.
- Sample data is synthetic and small; writes mutate an in-memory copy, not a
  real CRM/calendar/finance system.
- Latency is local in-process tool calls measured on the eval machine and
  varies with load; real integrations would add network latency and failure
  modes that retries only simulate here.
- `plan_id` binding proves the executed steps are the reviewed steps; it is
  not authentication — a real deployment must still authenticate who may
  approve. The negation guard is pattern-based and fail-safe (clarifying
  question), not a general language-understanding guarantee.

## 🗺️ Roadmap

1. Held-out paraphrase evaluation + planner error analysis
2. Real integrations behind the same tool interface (CRM, calendar, drafts
   folder, finance) with OAuth-scoped credentials
3. Per-step approve/reject UX with diffs and approval expiry
4. LLM planner vs deterministic baseline on the same golden set
   (accuracy, cost, latency)
5. Persistent store (SQLite/Postgres) + multi-user audit querying

## 📄 Licence

MIT — see [LICENSE](LICENSE).
