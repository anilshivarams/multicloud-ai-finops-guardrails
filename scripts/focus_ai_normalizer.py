#!/usr/bin/env python3
"""Multi-Cloud AI FinOps FOCUS 1.2 Normalizer, Chargeback & Anomaly Engine.

Ingests synthetic or exported AI usage CSVs from:
  - Azure (Azure OpenAI / Azure AI Foundry)
  - GCP (Vertex AI)
  - Huawei Cloud (ModelArts)

Normalizes all records into an official FinOps FOCUS 1.2 schema with x_-prefixed
AI telemetry extensions:
  ChargePeriodStart, ProviderName, ServiceName, BillingCurrency, EffectiveCost,
  Tags (cost_center, ai_workload, owner_team, environment),
  x_Model, x_InputTokens, x_OutputTokens, x_GpuHours, x_UtilizationPct,
  x_IsUntagged, x_IsIdleGpu

Zero third-party dependencies (Python 3 standard library only).
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

MISSING_TOKENS = {"", "none", "null", "n/a", "untagged", "unknown"}


@dataclass(frozen=True)
class FocusAiRecord:
    ChargePeriodStart: str
    ProviderName: str
    ServiceName: str
    BillingCurrency: str
    EffectiveCost: float
    Tags: dict[str, str]
    x_Model: str
    x_InputTokens: int
    x_OutputTokens: int
    x_GpuHours: float
    x_UtilizationPct: float
    x_IsUntagged: bool
    x_IsIdleGpu: bool


def _clean_tag(value: str | None, fallback: str = "untagged") -> str:
    cleaned = (value or "").strip().lower()
    return fallback if cleaned in MISSING_TOKENS else cleaned


def _parse_int(value: str | None) -> int:
    text = (value or "").strip()
    return int(float(text)) if text else 0


def _parse_float(value: str | None) -> float:
    text = (value or "").strip()
    return float(text) if text else 0.0


def _is_idle_gpu(gpu_hours: float, util_pct: float, total_tokens: int, idle_threshold_pct: float) -> bool:
    if gpu_hours <= 0.0:
        return False
    if util_pct > 0.0:
        return util_pct < idle_threshold_pct
    return gpu_hours >= 8.0 and total_tokens == 0


def _load_provider_csv(
    path: Path,
    provider: str,
    col_map: dict[str, str],
    idle_threshold_pct: float = 15.0,
) -> list[FocusAiRecord]:
    records: list[FocusAiRecord] = []
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            cost_center = _clean_tag(row.get(col_map["cost_center"]))
            workload = _clean_tag(row.get(col_map["workload"]))
            owner_team = _clean_tag(row.get(col_map["owner_team"]))
            environment = _clean_tag(row.get(col_map["environment"]), fallback="unknown")
            input_tokens = _parse_int(row.get(col_map["input_tokens"]))
            output_tokens = _parse_int(row.get(col_map["output_tokens"]))
            gpu_hours = _parse_float(row.get(col_map["gpu_hours"]))
            util_pct = _parse_float(row.get(col_map["util_pct"]))
            effective_cost = round(_parse_float(row.get(col_map["cost_usd"])), 4)

            is_untagged = any(val == "untagged" for val in (cost_center, workload, owner_team))
            is_idle = _is_idle_gpu(gpu_hours, util_pct, input_tokens + output_tokens, idle_threshold_pct)

            records.append(
                FocusAiRecord(
                    ChargePeriodStart=(row.get(col_map["date"]) or "").strip(),
                    ProviderName=provider,
                    ServiceName=(row.get(col_map["service"]) or "").strip(),
                    BillingCurrency="USD",
                    EffectiveCost=effective_cost,
                    Tags={
                        "cost_center": cost_center,
                        "ai_workload": workload,
                        "owner_team": owner_team,
                        "environment": environment,
                    },
                    x_Model=(row.get(col_map["model"]) or "").strip(),
                    x_InputTokens=input_tokens,
                    x_OutputTokens=output_tokens,
                    x_GpuHours=round(gpu_hours, 2),
                    x_UtilizationPct=round(util_pct, 2),
                    x_IsUntagged=is_untagged,
                    x_IsIdleGpu=is_idle,
                )
            )
    return records


AZURE_MAP = {
    "date": "date",
    "service": "service",
    "cost_center": "cost_center",
    "workload": "ai_workload",
    "owner_team": "owner_team",
    "environment": "environment",
    "model": "model",
    "input_tokens": "input_tokens",
    "output_tokens": "output_tokens",
    "gpu_hours": "gpu_hours",
    "util_pct": "utilization_pct",
    "cost_usd": "effective_cost_usd",
}

GCP_MAP = {
    "date": "usage_date",
    "service": "service_name",
    "cost_center": "label_cost_center",
    "workload": "label_ai_workload",
    "owner_team": "label_owner_team",
    "environment": "label_environment",
    "model": "model_name",
    "input_tokens": "prompt_tokens",
    "output_tokens": "completion_tokens",
    "gpu_hours": "accelerator_hours",
    "util_pct": "avg_utilization_pct",
    "cost_usd": "cost_usd",
}

HUAWEI_MAP = {
    "date": "bill_date",
    "service": "cloud_service",
    "cost_center": "tag_cost_center",
    "workload": "tag_ai_workload",
    "owner_team": "tag_owner_team",
    "environment": "tag_environment",
    "model": "model_flavor",
    "input_tokens": "input_tokens",
    "output_tokens": "output_tokens",
    "gpu_hours": "gpu_hours",
    "util_pct": "gpu_util_pct",
    "cost_usd": "effective_amount_usd",
}


def load_all_usage(
    azure_path: Path | None = None,
    gcp_path: Path | None = None,
    huawei_path: Path | None = None,
    idle_threshold_pct: float = 15.0,
) -> list[FocusAiRecord]:
    records: list[FocusAiRecord] = []
    if azure_path is not None:
        records.extend(_load_provider_csv(azure_path, "Azure", AZURE_MAP, idle_threshold_pct))
    if gcp_path is not None:
        records.extend(_load_provider_csv(gcp_path, "GCP", GCP_MAP, idle_threshold_pct))
    if huawei_path is not None:
        records.extend(_load_provider_csv(huawei_path, "HuaweiCloud", HUAWEI_MAP, idle_threshold_pct))
    return records


def detect_anomalies(
    records: list[FocusAiRecord],
    sigma_threshold: float = 3.0,
    spike_multiplier: float = 2.5,
) -> list[dict[str, Any]]:
    """Detect daily spend anomalies per cost center using leave-one-out 3-sigma."""
    daily_by_cc: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for rec in records:
        cost_center = rec.Tags["cost_center"]
        if cost_center == "untagged":
            continue
        daily_by_cc[cost_center][rec.ChargePeriodStart] += rec.EffectiveCost

    anomalies: list[dict[str, Any]] = []
    for cc, date_map in sorted(daily_by_cc.items()):
        if len(date_map) < 4:
            continue
        items = sorted(date_map.items())
        for idx, (day, spend) in enumerate(items):
            peers = [val for j, (_, val) in enumerate(items) if j != idx]
            mean_val = statistics.fmean(peers)
            stdev_val = statistics.pstdev(peers)
            median_val = statistics.median(peers)
            if stdev_val > 0.0:
                z_score = (spend - mean_val) / stdev_val
                if z_score >= sigma_threshold and spend > mean_val:
                    anomalies.append(
                        {
                            "cost_center": cc,
                            "date": day,
                            "daily_spend_usd": round(spend, 2),
                            "baseline_mean_usd": round(mean_val, 2),
                            "z_score": round(z_score, 2),
                            "method": f"{sigma_threshold:.1f}-sigma",
                        }
                    )
            elif median_val > 0.0 and spend >= median_val * spike_multiplier:
                anomalies.append(
                    {
                        "cost_center": cc,
                        "date": day,
                        "daily_spend_usd": round(spend, 2),
                        "baseline_mean_usd": round(median_val, 2),
                        "z_score": None,
                        "method": f"{spike_multiplier:.1f}x-median",
                    }
                )
    return anomalies


def build_report(
    records: list[FocusAiRecord],
    budgets_config: dict[str, Any],
    sigma_threshold: float = 3.0,
    spike_multiplier: float = 2.5,
    idle_threshold_pct: float = 15.0,
) -> dict[str, Any]:
    total_spend = round(sum(r.EffectiveCost for r in records), 2)
    total_input_tokens = sum(r.x_InputTokens for r in records)
    total_output_tokens = sum(r.x_OutputTokens for r in records)
    total_gpu_hours = round(sum(r.x_GpuHours for r in records), 2)

    by_provider: dict[str, float] = defaultdict(float)
    by_cost_center: dict[str, dict[str, Any]] = {}
    untagged_records: list[dict[str, Any]] = []
    idle_gpu_records: list[dict[str, Any]] = []

    for rec in records:
        cost_center = rec.Tags["cost_center"]
        by_provider[rec.ProviderName] += rec.EffectiveCost
        bucket = by_cost_center.setdefault(
            cost_center,
            {
                "cost_center": cost_center,
                "spend_usd": 0.0,
                "input_tokens": 0,
                "output_tokens": 0,
                "gpu_hours": 0.0,
                "providers": set(),
            },
        )
        bucket["spend_usd"] += rec.EffectiveCost
        bucket["input_tokens"] += rec.x_InputTokens
        bucket["output_tokens"] += rec.x_OutputTokens
        bucket["gpu_hours"] += rec.x_GpuHours
        bucket["providers"].add(rec.ProviderName)

        if rec.x_IsUntagged:
            untagged_records.append(asdict(rec))
        if rec.x_IsIdleGpu:
            idle_gpu_records.append(asdict(rec))

    cc_budgets = budgets_config.get("cost_centers", {})
    budget_evaluations: list[dict[str, Any]] = []
    for cc, stats in sorted(by_cost_center.items()):
        spend = round(stats["spend_usd"], 2)
        providers_sorted = sorted(stats["providers"])
        if cc == "untagged" or cc not in cc_budgets:
            budget_evaluations.append(
                {
                    "cost_center": cc,
                    "owner_team": "unassigned",
                    "providers": providers_sorted,
                    "spend_usd": spend,
                    "monthly_budget_usd": 0.0,
                    "utilization_pct": 0.0,
                    "status": "UNTAGGED" if cc == "untagged" else "UNBUDGETED",
                }
            )
            continue

        cfg = cc_budgets[cc]
        budget = float(cfg["monthly_budget_usd"])
        warn_pct = float(cfg.get("warning_pct", 70))
        crit_pct = float(cfg.get("critical_pct", 90))
        pct = round((spend / budget) * 100.0, 2) if budget > 0 else 0.0

        if pct >= 100.0:
            status = "BREACH"
        elif pct >= crit_pct:
            status = "CRITICAL"
        elif pct >= warn_pct:
            status = "WARNING"
        else:
            status = "OK"

        budget_evaluations.append(
            {
                "cost_center": cc,
                "owner_team": cfg.get("owner_team", "unknown"),
                "providers": providers_sorted,
                "spend_usd": spend,
                "monthly_budget_usd": round(budget, 2),
                "utilization_pct": pct,
                "status": status,
            }
        )

    untagged_spend = round(sum(r["EffectiveCost"] for r in untagged_records), 2)
    idle_gpu_spend = round(sum(r["EffectiveCost"] for r in idle_gpu_records), 2)
    anomalies = detect_anomalies(records, sigma_threshold=sigma_threshold, spike_multiplier=spike_multiplier)

    return {
        "schema": "FinOps-FOCUS-1.2-AI-Extensions",
        "period": budgets_config.get("period", "unknown"),
        "currency": budgets_config.get("currency", "USD"),
        "idle_threshold_pct": idle_threshold_pct,
        "summary": {
            "total_records": len(records),
            "total_spend_usd": total_spend,
            "total_input_tokens": total_input_tokens,
            "total_output_tokens": total_output_tokens,
            "total_gpu_hours": total_gpu_hours,
            "untagged_spend_usd": untagged_spend,
            "untagged_spend_pct": round((untagged_spend / total_spend) * 100.0, 2) if total_spend > 0 else 0.0,
            "idle_gpu_spend_usd": idle_gpu_spend,
            "anomaly_count": len(anomalies),
        },
        "spend_by_provider": {k: round(v, 2) for k, v in sorted(by_provider.items())},
        "budget_evaluations": budget_evaluations,
        "anomalies": anomalies,
        "untagged_records": untagged_records,
        "idle_gpu_records": idle_gpu_records,
        "normalized_records": [asdict(r) for r in records],
    }


def render_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    idle_threshold = float(report.get("idle_threshold_pct", 15.0))
    lines = [
        f"# Multi-Cloud AI FinOps Executive Chargeback Report ({report['period']})",
        "",
        f"- **Schema:** `{report['schema']}`",
        f"- **Total AI Spend ({report['currency']}):** ${s['total_spend_usd']:,.2f} across {s['total_records']} normalized records",
        f"- **Total Tokens:** {s['total_input_tokens']:,} input / {s['total_output_tokens']:,} output",
        f"- **Total GPU Hours:** {s['total_gpu_hours']:,.2f} hrs",
        f"- **Untagged Spend:** ${s['untagged_spend_usd']:,.2f} ({s['untagged_spend_pct']:.2f}%)",
        f"- **Idle GPU Waste Detected:** ${s['idle_gpu_spend_usd']:,.2f}",
        f"- **Spend Anomalies Flagged:** {s['anomaly_count']}",
        "",
        "## Spend by Cloud Provider",
        "",
        "| ProviderName | EffectiveCost (USD) | Share (%) |",
        "|---|---:|---:|",
    ]
    total = s["total_spend_usd"] or 1.0
    for prov, spend in report["spend_by_provider"].items():
        lines.append(f"| {prov} | ${spend:,.2f} | {(spend / total) * 100.0:.1f}% |")

    lines.extend(
        [
            "",
            "## Cost-Center Budget Evaluation",
            "",
            "| Cost Center | Owner Team | Providers | Spend (USD) | Budget (USD) | Utilization | Status |",
            "|---|---|---|---:|---:|---:|---|",
        ]
    )
    for ev in report["budget_evaluations"]:
        provs = ", ".join(ev["providers"])
        lines.append(
            f"| {ev['cost_center']} | {ev['owner_team']} | {provs} | "
            f"${ev['spend_usd']:,.2f} | ${ev['monthly_budget_usd']:,.2f} | "
            f"{ev['utilization_pct']:.1f}% | **{ev['status']}** |"
        )

    lines.extend(["", "## Spend Anomalies (Leave-One-Out 3-Sigma)", ""])
    if report["anomalies"]:
        lines.append("| Cost Center | ChargePeriodStart | Daily Spend (USD) | Baseline Mean (USD) | Z-Score | Method |")
        lines.append("|---|---|---:|---:|---:|---|")
        for anom in report["anomalies"]:
            z_display = "N/A" if anom["z_score"] is None else str(anom["z_score"])
            lines.append(
                f"| {anom['cost_center']} | {anom['date']} | ${anom['daily_spend_usd']:,.2f} | "
                f"${anom['baseline_mean_usd']:,.2f} | {z_display} | {anom['method']} |"
            )
    else:
        lines.append("No daily spend anomalies detected.")

    lines.extend(["", f"## Idle GPU Capacity Waste (<{idle_threshold:g}% Utilization)", ""])
    if report["idle_gpu_records"]:
        lines.append(
            "| ChargePeriodStart | ProviderName | Cost Center | Workload | x_Model | x_GpuHours | x_UtilizationPct | EffectiveCost (USD) |"
        )
        lines.append("|---|---|---|---|---|---:|---:|---:|")
        for rec in report["idle_gpu_records"]:
            tags = rec["Tags"]
            lines.append(
                f"| {rec['ChargePeriodStart']} | {rec['ProviderName']} | {tags['cost_center']} | {tags['ai_workload']} | "
                f"{rec['x_Model']} | {rec['x_GpuHours']:.1f} | {rec['x_UtilizationPct']:.1f}% | ${rec['EffectiveCost']:,.2f} |"
            )
    else:
        lines.append("No idle GPU waste detected.")

    lines.extend(["", "## Untagged Spend Findings", ""])
    if report["untagged_records"]:
        lines.append("| ChargePeriodStart | ProviderName | ServiceName | Workload | x_Model | EffectiveCost (USD) |")
        lines.append("|---|---|---|---|---|---:|")
        for rec in report["untagged_records"]:
            tags = rec["Tags"]
            lines.append(
                f"| {rec['ChargePeriodStart']} | {rec['ProviderName']} | {rec['ServiceName']} | {tags['ai_workload']} | "
                f"{rec['x_Model']} | ${rec['EffectiveCost']:,.2f} |"
            )
    else:
        lines.append("Zero untagged spend detected.")

    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Multi-Cloud AI FinOps FOCUS 1.2 Normalizer and Chargeback CLI")
    parser.add_argument("--azure", type=Path, help="Path to Azure OpenAI / AI Foundry usage CSV")
    parser.add_argument("--gcp", type=Path, help="Path to GCP Vertex AI usage CSV")
    parser.add_argument("--huawei", type=Path, help="Path to Huawei Cloud ModelArts usage CSV")
    parser.add_argument("--budgets", type=Path, required=True, help="Path to multi-cloud budgets JSON")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown", help="Stdout output format")
    parser.add_argument("--json-out", type=Path, help="Optional path to write full JSON report")
    parser.add_argument("--markdown-out", type=Path, help="Optional path to write Markdown report")
    parser.add_argument("--sigma", type=float, default=3.0, help="Z-score threshold for anomaly detection")
    parser.add_argument("--idle-threshold", type=float, default=15.0, help="GPU utilization % below which spend is idle")
    parser.add_argument("--fail-on-breach", action="store_true", help="Exit 2 if any cost center is in BREACH")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not any((args.azure, args.gcp, args.huawei)):
        print("Error: provide at least one of --azure, --gcp, or --huawei", file=sys.stderr)
        return 1

    budgets_config = json.loads(args.budgets.read_text(encoding="utf-8"))
    records = load_all_usage(
        azure_path=args.azure,
        gcp_path=args.gcp,
        huawei_path=args.huawei,
        idle_threshold_pct=args.idle_threshold,
    )
    report = build_report(
        records,
        budgets_config,
        sigma_threshold=args.sigma,
        idle_threshold_pct=args.idle_threshold,
    )
    markdown = render_markdown(report)

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if args.markdown_out:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(markdown, encoding="utf-8")

    if args.format == "json":
        print(json.dumps(report, indent=2, allow_nan=False))
    else:
        print(markdown)

    if args.fail_on_breach and any(ev["status"] == "BREACH" for ev in report["budget_evaluations"]):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
