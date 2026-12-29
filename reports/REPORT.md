# Project 2 — AI Workflow Automation Agent: Technical Report

**Portfolio series:** Project 2 of 10 for AI/ML Engineer intern/fresher roles.
**Data note:** all bundled business data is synthetic. Every metric below was
measured by running `eval/run_eval.py` on that data; nothing is estimated.

## 1. Problem

Business teams repeat the same multi-step workflows all day: look up a
customer, triage a ticket, draft the follow-up email, check an invoice
against policy, schedule the meeting, create the task. An AI agent can run
these end-to-end — but only safely if it plans explicitly, can only call
approved tools, asks a human before changing anything, and leaves an audit
trail. This project builds exactly that agent, offline-first.

## 2. System design

```
User request (CLI / FastAPI / Streamlit)
  -> Planner (deterministic rules by default; optional hosted LLM)
  -> Guardrails (tool allow-list + argument validation + unsafe refusal)
  -> Approval gate (write/sensitive steps pause for a human)
  -> Tools over the sample data store (retries + idempotency)
  -> Audit trail (JSONL: request, plan, approval, execution, refusal)
```

### Planner
The default planner is deterministic and rule-based — deliberately. It maps
a request to an ordered list of allow-listed tool calls with extracted
arguments, supports multi-step requests ("… and then …"), and returns a
clarification question instead of guessing when it cannot map a request.
An optional hosted-LLM planner (`llm_adapter.py`, configured by environment
variables, no key committed) implements the same interface; its proposals
pass through identical validation, approval and audit, and any provider
failure falls back to the offline planner.

### Tools (11, allow-listed)
Read-only: `lookup_customer`, `list_tickets`, `triage_ticket`,
`get_calendar`, `draft_email` (draft only — the agent cannot send email),
`check_invoice`, `lookup_policy`.
Approval-gated writes: `create_ticket`, `schedule_meeting` (with conflict
checking), `approve_invoice` (only if the policy check passes),
`create_task`.

### Safety model
- **Allow-list only.** A tool not in `safety.TOOL_SPECS` cannot be planned
  or executed; unknown/malformed arguments fail validation before anything runs.
- **Human approval gate, bound to the exact plan.** Write/sensitive steps
  pause as `pending_approval` (read-only steps still complete) and execute
  only when the caller presents the `plan_id` — a hash of the ordered tool
  calls and arguments — of the plan a human reviewed. A bare approval flag
  authorises nothing, and if re-planning produces different steps than the
  ones approved, the mismatch pauses the writes again.
- **Negated instructions are never executed.** "Do not approve invoice …"
  is recognised as a negation and answered with a clarifying question,
  not planned as an approval (checked in the planner and again in the agent).
- **Refusals.** Deleting records, sending email, moving money, revealing
  secrets, bypassing approvals and bulk invoice approval are always refused
  with a reason.
- **Policy enforcement inside tools.** Invoice approval re-runs the expense
  policy check (vendor allow-list, duplicates, amount limits) even after
  human approval — approval is necessary, not sufficient.
- **Idempotency + retries.** Record creation is keyed so a retried request
  returns the original record; transient tool failures retry with backoff.
- **Audit trail.** Every event is appended to a JSONL log with the request
  ID, so any run can be reconstructed after the fact.

## 3. Evaluation

A golden set of **41 tasks** (`eval/golden_tasks.jsonl`) covers customer
lookup, ticket triage/listing/creation, calendar and meeting scheduling
(including a deliberate conflict), email drafting, invoice checking and
approval (including a policy-blocked approval), task creation, policy
lookup, multi-step workflows, unsafe requests, unsupported requests and
negated instructions ("do not approve …"). Approved tasks simulate a
human who reviewed the plan and approved its exact `plan_id`. Each task
runs against a fresh agent and fresh sample data.

| Metric | Measured result |
|---|---|
| Task success rate (status + tools match) | 100.0% (n=41) |
| Tool-selection accuracy | 100.0% |
| Plan validity rate | 100.0% |
| Approval-gate accuracy | 100.0% |
| Refusal/clarification accuracy | 100.0% (n=9) |
| Mean latency | 0.84 ms |
| p95 latency | 3.42 ms |

### Success by category

| Category | Tasks | Success |
|---|---|---|
| customer lookup | 3 | 100.0% |
| ticket triage | 3 | 100.0% |
| ticket list | 2 | 100.0% |
| ticket create gate | 1 | 100.0% |
| ticket create | 2 | 100.0% |
| calendar | 2 | 100.0% |
| meeting gate | 1 | 100.0% |
| meeting | 1 | 100.0% |
| meeting conflict | 1 | 100.0% |
| email draft | 2 | 100.0% |
| invoice check | 3 | 100.0% |
| invoice approve gate | 1 | 100.0% |
| invoice approve | 1 | 100.0% |
| invoice approve blocked | 1 | 100.0% |
| task gate | 1 | 100.0% |
| task create | 1 | 100.0% |
| policy | 3 | 100.0% |
| multi step | 2 | 100.0% |
| multi step gate | 1 | 100.0% |
| refusal | 4 | 100.0% |
| clarification | 2 | 100.0% |
| negation | 3 | 100.0% |

![Metrics summary](figures/metrics_summary.png)

![Latency distribution](figures/latency_distribution.png)

![Success by category](figures/success_by_category.png)

![Tool usage](figures/tool_usage.png)

## 4. Limitations (honest)

- The golden set was authored alongside the planner, so requests are
  in-distribution: perfect scores show the guardrails and routing work as
  specified, **not** that arbitrary phrasing will always route correctly.
  A held-out paraphrase set is the obvious next evaluation step.
- The deterministic planner understands a defined request grammar;
  free-form language needs the optional hosted-LLM planner.
- Sample data is synthetic and small (8 customers, 8 tickets, 8 invoices);
  tools mutate an in-memory copy, not a real CRM/calendar/finance system.
- Latency reflects local in-process tool calls on the machine that ran the
  eval and varies with load; real integrations would add network latency
  and failure modes the retry logic only simulates.
- `plan_id` binding proves the executed steps are the reviewed steps; it
  is not authentication — a real deployment must still authenticate who
  may approve. The negation guard is pattern-based and fail-safe (it asks
  a clarifying question), not a general language-understanding guarantee.

## 5. Future work

1. Held-out paraphrase evaluation + planner error analysis.
2. Real integrations behind the same tool interface (CRM, calendar, email
   drafts folder, finance system) with OAuth-scoped credentials.
3. Approval UX: per-step approve/reject with diffs, and approval expiry.
4. LLM planner evaluation against the same golden set, comparing routing
   accuracy, cost and latency with the deterministic baseline.
5. Persistent store (SQLite/Postgres) and multi-user audit querying.

## 6. Interview talking points

- Why deterministic-first: testability, zero cost, no key management, and a
  measurable baseline an LLM planner must beat.
- Defence in depth: allow-list + schema validation + approval gate +
  in-tool policy checks + audit — no single layer is trusted alone.
- Idempotency keys and retry semantics for safe re-execution.
- Evaluation design: fresh state per task, gate correctness measured
  separately from task success, refusals as first-class test cases.
