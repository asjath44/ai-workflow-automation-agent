#!/usr/bin/env python3
"""Generate all report/README figures (PNG + SVG) from measured results.

    python reports/make_figures.py            # PNG and SVG
    python reports/make_figures.py --svg-only # SVG only

Figures: architecture diagram, metrics summary, latency distribution,
success by task category. Data comes from eval/results.json, which is
produced by actually running eval/run_eval.py — run that first.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIG_DIR = ROOT / "reports" / "figures"
NAVY, TEAL, AMBER, GREY = "#1f3a5f", "#1b998b", "#e8a13a", "#6b7280"
plt.rcParams.update({"font.family": "DejaVu Sans", "axes.titlesize": 12, "axes.labelsize": 10})


def save(fig, name: str, formats: list[str]) -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    for fmt in formats:
        fig.savefig(FIG_DIR / f"{name}.{fmt}", dpi=200, bbox_inches="tight")
    plt.close(fig)
    print(f"wrote {name} ({', '.join(formats)})")


def architecture(formats: list[str]) -> None:
    fig, ax = plt.subplots(figsize=(11, 4.6))
    ax.set_xlim(0, 11)
    ax.set_ylim(0, 4.6)
    ax.axis("off")
    boxes = [
        (0.2, 1.7, 1.9, 1.3, NAVY, "User request\nCLI · API · UI"),
        (2.5, 1.7, 1.9, 1.3, TEAL, "Planner\noffline rules\n(optional LLM)"),
        (4.8, 1.7, 1.9, 1.3, AMBER, "Guardrails\nallow-list +\nvalidation"),
        (7.1, 2.9, 1.7, 1.1, "#b45309", "Human approval\ngate (writes)"),
        (7.1, 0.7, 1.7, 1.1, TEAL, "Read tools\nrun immediately"),
        (9.2, 1.7, 1.6, 1.3, NAVY, "Tools + sample\ndata store"),
        (3.9, 0.05, 3.6, 0.85, GREY, "Audit trail (JSONL)\nplan · approval · execution · refusal"),
    ]
    for x, y, w, h, colour, label in boxes:
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.06,rounding_size=0.12",
                                    facecolor=colour, edgecolor="none"))
        ax.text(x + w / 2, y + h / 2, label, ha="center", va="center",
                color="white", fontsize=9, weight="bold")
    arrows = [((2.1, 2.35), (2.5, 2.35)), ((4.4, 2.35), (4.8, 2.35)),
              ((6.7, 2.6), (7.1, 3.3)), ((6.7, 2.1), (7.1, 1.3)),
              ((8.8, 3.45), (9.5, 3.0)), ((8.8, 1.25), (9.5, 1.9)),
              ((5.7, 1.7), (6.2, 0.9))]
    for start, end in arrows:
        ax.add_patch(FancyArrowPatch(start, end, arrowstyle="->", mutation_scale=14, color=NAVY))
    ax.set_title("AI Workflow Automation Agent — architecture", weight="bold", color=NAVY)
    save(fig, "architecture", formats)


def metrics_summary(results: dict, formats: list[str]) -> None:
    m = results["metrics"]
    labels = ["Task\nsuccess", "Tool\nselection", "Plan\nvalidity",
              "Approval\ngate", "Refusal\naccuracy"]
    values = [m["task_success_rate"], m["tool_selection_accuracy"], m["plan_validity_rate"],
              m["approval_gate_accuracy"], m["refusal_accuracy"]]
    fig, ax = plt.subplots(figsize=(8, 4.2))
    bars = ax.bar(labels, [v * 100 for v in values], color=[NAVY, TEAL, TEAL, AMBER, "#b45309"])
    ax.set_ylim(0, 112)
    ax.set_ylabel("%")
    ax.set_title(f"Measured evaluation metrics (n={m['n_tasks']} golden tasks)", weight="bold", color=NAVY)
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, value * 100 + 2, f"{value * 100:.1f}%",
                ha="center", weight="bold")
    ax.spines[["top", "right"]].set_visible(False)
    save(fig, "metrics_summary", formats)


def latency_distribution(results: dict, formats: list[str]) -> None:
    latencies = [t["latency_ms"] for t in results["tasks"]]
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.hist(latencies, bins=12, color=TEAL, edgecolor="white")
    mean = results["metrics"]["mean_latency_ms"]
    p95 = results["metrics"]["p95_latency_ms"]
    ax.axvline(mean, color=NAVY, linestyle="--", label=f"mean {mean:.2f} ms")
    ax.axvline(p95, color=AMBER, linestyle="--", label=f"p95 {p95:.2f} ms")
    ax.set_xlabel("End-to-end run latency (ms)")
    ax.set_ylabel("Tasks")
    ax.set_title("Latency distribution across golden tasks", weight="bold", color=NAVY)
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    save(fig, "latency_distribution", formats)


def success_by_category(results: dict, formats: list[str]) -> None:
    by_cat = results["by_category"]
    labels = [c.replace("_", "\n") for c in by_cat]
    rates = [v["success_rate"] * 100 for v in by_cat.values()]
    counts = [v["n"] for v in by_cat.values()]
    fig, ax = plt.subplots(figsize=(10, 4.4))
    bars = ax.bar(labels, rates, color=NAVY)
    ax.set_ylim(0, 118)
    ax.set_ylabel("Task success (%)")
    ax.set_title("Task success by category (label = tasks in category)", weight="bold", color=NAVY)
    for bar, rate, n in zip(bars, rates, counts):
        ax.text(bar.get_x() + bar.get_width() / 2, rate + 2, f"n={n}", ha="center", fontsize=8)
    plt.setp(ax.get_xticklabels(), fontsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    save(fig, "success_by_category", formats)


def tool_usage(results: dict, formats: list[str]) -> None:
    usage = Counter()
    for task in results["tasks"]:
        usage.update(t for t in task["actual_tools"].split("|") if t)
    tools, counts = zip(*usage.most_common())
    fig, ax = plt.subplots(figsize=(8.5, 4.4))
    ax.barh(list(reversed(tools)), list(reversed(counts)), color=TEAL)
    ax.set_xlabel("Times planned across golden tasks")
    ax.set_title("Tool usage across the golden task set", weight="bold", color=NAVY)
    ax.spines[["top", "right"]].set_visible(False)
    save(fig, "tool_usage", formats)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--svg-only", action="store_true")
    args = parser.parse_args()
    formats = ["svg"] if args.svg_only else ["png", "svg"]
    results = json.loads((ROOT / "eval" / "results.json").read_text(encoding="utf-8"))
    architecture(formats)
    metrics_summary(results, formats)
    latency_distribution(results, formats)
    success_by_category(results, formats)
    tool_usage(results, formats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
