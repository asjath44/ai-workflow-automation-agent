#!/usr/bin/env python3
"""Generate reports/REPORT.md and the multi-page PDF report.

    PYTHONPATH=src python eval/run_eval.py     # measure first
    python reports/make_figures.py             # figures from measurements
    python reports/generate_report.py          # this report

All numbers in the report are read from eval/results.json at generation
time, so the report can never drift from the measured evaluation.
"""

from __future__ import annotations

import json
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_metrics() -> tuple[dict, dict]:
    results = json.loads((ROOT / "eval" / "results.json").read_text(encoding="utf-8"))
    return results["metrics"], results["by_category"]


def markdown(m: dict, by_category: dict) -> str:
    category_rows = "\n".join(
        f"| {cat.replace('_', ' ')} | {v['n']} | {v['success_rate'] * 100:.1f}% |"
        for cat, v in by_category.items()
    )
    return f"""# Project 2 — AI Workflow Automation Agent: Technical Report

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

A golden set of **{m['n_tasks']} tasks** (`eval/golden_tasks.jsonl`) covers customer
lookup, ticket triage/listing/creation, calendar and meeting scheduling
(including a deliberate conflict), email drafting, invoice checking and
approval (including a policy-blocked approval), task creation, policy
lookup, multi-step workflows, unsafe requests, unsupported requests and
negated instructions ("do not approve …"). Approved tasks simulate a
human who reviewed the plan and approved its exact `plan_id`. Each task
runs against a fresh agent and fresh sample data.

| Metric | Measured result |
|---|---|
| Task success rate (status + tools match) | {m['task_success_rate'] * 100:.1f}% (n={m['n_tasks']}) |
| Tool-selection accuracy | {m['tool_selection_accuracy'] * 100:.1f}% |
| Plan validity rate | {m['plan_validity_rate'] * 100:.1f}% |
| Approval-gate accuracy | {m['approval_gate_accuracy'] * 100:.1f}% |
| Refusal/clarification accuracy | {m['refusal_accuracy'] * 100:.1f}% (n={m['n_refusal_tasks']}) |
| Mean latency | {m['mean_latency_ms']:.2f} ms |
| p95 latency | {m['p95_latency_ms']:.2f} ms |

### Success by category

| Category | Tasks | Success |
|---|---|---|
{category_rows}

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
"""


def pdf(m: dict, by_category: dict, md_text: str) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    out = ROOT / "reports" / "Project_2_AI_Workflow_Agent_Report.pdf"
    navy = "#1f3a5f"

    def text_page(pdf_pages, title: str, body: str) -> None:
        fig = plt.figure(figsize=(8.27, 11.69))  # A4
        fig.text(0.08, 0.94, title, fontsize=16, weight="bold", color=navy, va="top")
        wrapped = "\n".join(
            textwrap.fill(paragraph, width=92) if paragraph.strip() else ""
            for paragraph in body.split("\n")
        )
        fig.text(0.08, 0.89, wrapped, fontsize=10, va="top", family="DejaVu Sans")
        pdf_pages.savefig(fig)
        plt.close(fig)

    def figure_page(pdf_pages, title: str, image: str, caption: str) -> None:
        fig = plt.figure(figsize=(8.27, 11.69))
        fig.text(0.08, 0.94, title, fontsize=15, weight="bold", color=navy, va="top")
        img = plt.imread(ROOT / "reports" / "figures" / image)
        ax = fig.add_axes([0.06, 0.38, 0.88, 0.5])
        ax.imshow(img)
        ax.axis("off")
        fig.text(0.08, 0.33, textwrap.fill(caption, width=92), fontsize=10, va="top")
        pdf_pages.savefig(fig)
        plt.close(fig)

    with PdfPages(out) as pdf_pages:
        text_page(pdf_pages, "Project 2 — AI Workflow Automation Agent",
                  "Technical report · Project 2 of 10 in a real-world AI/ML portfolio series\n"
                  "for AI/ML Engineer intern/fresher roles.\n\n"
                  "An offline-first, guardrailed workflow agent: it plans multi-step tool\n"
                  "calls from natural-language business requests, executes only allow-listed\n"
                  "tools with validated arguments, pauses for human approval before any\n"
                  "write or sensitive action, and records every decision in an audit trail.\n\n"
                  "All bundled business data is synthetic. Every metric in this report was\n"
                  "measured by running the included evaluation harness on that data.")
        figure_page(pdf_pages, "Architecture", "architecture.png",
                    "Request flow: planner -> guardrails (allow-list + validation) -> human "
                    "approval gate for writes, immediate execution for reads -> tools over the "
                    "sample data store, with a JSONL audit trail recording every event.")
        text_page(pdf_pages, "Design decisions",
                  "Deterministic planner by default. Rule-based routing is transparent, "
                  "unit-testable, free and needs no API key. An optional hosted-LLM planner "
                  "shares the same interface; its proposals pass identical validation, "
                  "approval and audit, and provider failures fall back offline.\n\n"
                  "Eleven allow-listed tools. Read-only: customer lookup, ticket list/triage, "
                  "calendar, email drafting (draft only, never sends), invoice policy check, "
                  "policy lookup. Approval-gated writes: create ticket, schedule meeting "
                  "(conflict-checked), approve invoice (policy re-checked inside the tool), "
                  "create task.\n\n"
                  "Safety in depth. Allow-list + argument schemas + unsafe-request refusals + "
                  "human approval gate + in-tool policy enforcement + idempotency keys + "
                  "bounded retries + append-only audit log. No single layer is trusted alone.")
        text_page(pdf_pages, "Measured evaluation results",
                  f"Golden task set: n={m['n_tasks']} tasks, fresh agent and data per task.\n\n"
                  f"Task success rate:            {m['task_success_rate'] * 100:.1f}%\n"
                  f"Tool-selection accuracy:      {m['tool_selection_accuracy'] * 100:.1f}%\n"
                  f"Plan validity rate:           {m['plan_validity_rate'] * 100:.1f}%\n"
                  f"Approval-gate accuracy:       {m['approval_gate_accuracy'] * 100:.1f}%\n"
                  f"Refusal/clarification:        {m['refusal_accuracy'] * 100:.1f}% (n={m['n_refusal_tasks']})\n"
                  f"Mean latency:                 {m['mean_latency_ms']:.2f} ms\n"
                  f"p95 latency:                  {m['p95_latency_ms']:.2f} ms\n\n"
                  "Categories covered: " + ", ".join(
                      f"{c.replace('_', ' ')} (n={v['n']})" for c, v in by_category.items()) + ".")
        figure_page(pdf_pages, "Metrics summary", "metrics_summary.png",
                    "All five headline metrics measured on the golden set. See Limitations: "
                    "the set was authored alongside the planner, so this validates the "
                    "specified behaviour rather than arbitrary phrasing.")
        figure_page(pdf_pages, "Latency and category success", "latency_distribution.png",
                    "End-to-end run latency is sub-millisecond to a few milliseconds locally "
                    "because tools are in-process; real integrations would add network latency.")
        figure_page(pdf_pages, "Success by category", "success_by_category.png",
                    "Per-category success with category sizes. Deliberate failure cases "
                    "(meeting conflict, policy-blocked invoice) count as successes when the "
                    "agent fails them correctly.")
        text_page(pdf_pages, "Limitations and future work",
                  "Limitations. Golden tasks are in-distribution (authored with the planner); "
                  "the deterministic planner covers a defined request grammar; sample data is "
                  "synthetic and small; writes mutate an in-memory store, not real systems.\n\n"
                  "Future work. Held-out paraphrase evaluation; real CRM/calendar/finance "
                  "integrations behind the same tool interface; per-step approval UX with "
                  "diffs; LLM-planner comparison on the same golden set (accuracy, cost, "
                  "latency); persistent store and multi-user audit querying.\n\n"
                  "Interview talking points. Deterministic-first baselines; defence-in-depth "
                  "guardrails; idempotency and retry semantics; measuring gate correctness "
                  "and refusals as first-class evaluation targets.")
    return out


def main() -> int:
    metrics, by_category = load_metrics()
    md_text = markdown(metrics, by_category)
    (ROOT / "reports" / "REPORT.md").write_text(md_text, encoding="utf-8")
    print("wrote reports/REPORT.md")
    out = pdf(metrics, by_category, md_text)
    print(f"wrote {out.relative_to(ROOT)} ({out.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
