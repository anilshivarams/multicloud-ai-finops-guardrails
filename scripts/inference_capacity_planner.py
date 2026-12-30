#!/usr/bin/env python3
"""Multi-cloud capacity and cost planner for multimodal inference.

Compares a colocated deployment with independently scaled tokenize, encode,
prefill, and decode pools across Azure, GCP, and Huawei Cloud. Each stage is
sized for its highest load across the supplied traffic scenarios.

Inspired by Cloudflare Workers AI, "Beyond prefill-decode: scaling open-weight
multimodal LLMs with TEPD disaggregation" (23 Dec 2026):
https://blog.cloudflare.com/tepd-disaggregation/

Offline planning model. Zero third-party dependencies (Python 3.11+).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from fractions import Fraction
from pathlib import Path
from typing import Any

STAGES = ("tokenize", "encode", "prefill", "decode")
PROVIDERS = ("Azure", "GCP", "HuaweiCloud")
STAGE_UNITS = {
    "tokenize": "prompt_tokens/s",
    "encode": "images/s",
    "prefill": "uncached_prompt_tokens/s",
    "decode": "output_tokens/s",
}
SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


class InputError(ValueError):
    """Raised when the planning input is invalid."""


def obj(value: Any, path: str, required: tuple[str, ...], optional: tuple[str, ...] = ()) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise InputError(f"{path}: expected an object")
    missing = sorted(set(required) - set(value))
    unknown = sorted(set(value) - set(required) - set(optional))
    if missing:
        raise InputError(f"{path}: missing fields: {', '.join(missing)}")
    if unknown:
        raise InputError(f"{path}: unknown fields: {', '.join(unknown)}")
    return value


def array(value: Any, path: str, *, non_empty: bool = True) -> list[Any]:
    if not isinstance(value, list) or (non_empty and not value):
        raise InputError(f"{path}: expected a {'non-empty ' if non_empty else ''}list")
    return value


def ident(value: Any, path: str) -> str:
    if not isinstance(value, str) or not SAFE_ID.fullmatch(value):
        raise InputError(f"{path}: expected an identifier of 1-64 letters, digits, '.', '_' or '-'")
    return value


def num(value: Any, path: str, *, minimum: int = 0, positive: bool = False, maximum: int = 10**12) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InputError(f"{path}: expected a number")
    if value < minimum or value > maximum or (positive and value <= 0):
        raise InputError(f"{path}: value out of allowed range")
    if isinstance(value, float) and not math.isfinite(value):
        raise InputError(f"{path}: expected a finite number")
    return Fraction(str(value))


def integer(value: Any, path: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum or value > 10**9:
        raise InputError(f"{path}: expected an integer >= {minimum}")
    return value


def ratio(value: Any, path: str, *, positive: bool = False) -> Fraction:
    return num(value, path, positive=positive, maximum=1)


def money(value: Fraction) -> str:
    """Format USD with two decimals, rounding half up for non-negative values."""
    cents = math.floor(value * 100 + Fraction(1, 2))
    return f"{cents // 100}.{cents % 100:02d}"


def display(value: Fraction) -> float:
    return round(float(value), 4)


def scenario_loads(raw: Any) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    scenarios: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, item in enumerate(array(raw, "scenarios")):
        p = f"scenarios[{i}]"
        s = obj(
            item,
            p,
            (
                "name",
                "requests_per_second",
                "prompt_tokens_per_request",
                "prompt_cache_hit_fraction",
                "images_per_request",
                "image_cache_hit_fraction",
                "output_tokens_per_request",
            ),
        )
        name = ident(s["name"], f"{p}.name")
        if name in seen:
            raise InputError(f"{p}.name: duplicate scenario '{name}'")
        seen.add(name)
        rps = num(s["requests_per_second"], f"{p}.requests_per_second")
        prompt = num(s["prompt_tokens_per_request"], f"{p}.prompt_tokens_per_request")
        prompt_hit = ratio(s["prompt_cache_hit_fraction"], f"{p}.prompt_cache_hit_fraction")
        images = num(s["images_per_request"], f"{p}.images_per_request")
        image_hit = ratio(s["image_cache_hit_fraction"], f"{p}.image_cache_hit_fraction")
        output = num(s["output_tokens_per_request"], f"{p}.output_tokens_per_request")
        scenarios.append(
            {
                "name": name,
                "rps": rps,
                "loads": {
                    # Every prompt is tokenized to determine which prefix is cached.
                    "tokenize": rps * prompt,
                    "encode": rps * images * (1 - image_hit),
                    "prefill": rps * prompt * (1 - prompt_hit),
                    "decode": rps * output,
                },
            }
        )
    peaks: dict[str, dict[str, Any]] = {}
    for stage in STAGES:
        peak = max(scenarios, key=lambda s: s["loads"][stage])
        peaks[stage] = {"load": peak["loads"][stage], "scenario": peak["name"]}
    return scenarios, peaks


def pool_size(load: Fraction, capacity: Fraction, utilization: Fraction, ha: bool) -> tuple[int, int]:
    """Return (capacity replicas, spare replicas). Idle stages get no replicas."""
    if load == 0:
        return 0, 0
    return math.ceil(load / (capacity * utilization)), int(ha)


def parse_common(raw: dict[str, Any], p: str) -> dict[str, Any]:
    return {
        "instance": ident(raw["instance"], f"{p}.instance"),
        "hourly": num(raw["hourly_usd"], f"{p}.hourly_usd", positive=True),
        "gpus": integer(raw["gpus"], f"{p}.gpus"),
        "max_replicas": integer(raw["max_replicas"], f"{p}.max_replicas", minimum=1),
    }


def stage_pool(
    options: Any,
    p: str,
    stage: str,
    load: Fraction,
    utilization: Fraction,
    ha: bool,
    hours: Fraction,
) -> list[dict[str, Any]]:
    candidates = []
    seen: set[str] = set()
    for i, item in enumerate(array(options, p)):
        q = f"{p}[{i}]"
        raw = obj(item, q, ("instance", "hourly_usd", "gpus", "max_replicas", "units_per_second"))
        c = parse_common(raw, q)
        capacity = num(raw["units_per_second"], f"{q}.units_per_second", positive=True)
        if c["instance"] in seen:
            raise InputError(f"{q}.instance: duplicate instance '{c['instance']}'")
        seen.add(c["instance"])
        if stage == "tokenize" and c["gpus"] != 0:
            raise InputError(f"{q}.gpus: disaggregated tokenization must use a CPU-only instance")
        base, spare = pool_size(load, capacity, utilization, ha)
        total = base + spare
        total_gpus = total * c["gpus"]
        cost = total * c["hourly"] * hours
        utilizations = load / (total * capacity) if total else Fraction(0)
        candidates.append(
            {
                "instance": c["instance"],
                "capacity_replicas": base,
                "spare_replicas": spare,
                "replicas": total,
                "max_replicas": c["max_replicas"],
                "gpus": total_gpus,
                "cost": cost,
                "peak_utilization": display(utilizations),
                "within_quota": total <= c["max_replicas"],
            }
        )
    # Prefer options that fit their replica quota, then lowest cost, fewest GPUs,
    # and instance name for a deterministic result.
    return sorted(candidates, key=lambda c: (not c["within_quota"], c["cost"], c["gpus"], c["instance"]))


def select_disaggregated(candidates: dict[str, list[dict[str, Any]]], max_gpus: int) -> dict[str, dict[str, Any]]:
    """Find the cheapest combination that satisfies replica and GPU quotas.

    Dynamic programming retains a Pareto frontier of GPU count and cost.
    If no combination fits, return the independent per-stage choices so the
    report can explain the violated constraints.
    """
    fallback = {st: candidates[st][0] for st in STAGES}
    # Frontier entries: gpu count -> (cost, selected pools).
    frontier: dict[int, tuple[Fraction, dict[str, dict[str, Any]]]] = {0: (Fraction(0), {})}
    for st in STAGES:
        expanded: dict[int, tuple[Fraction, dict[str, dict[str, Any]]]] = {}
        for gpus, (cost, pools) in frontier.items():
            for c in candidates[st]:
                if not c["within_quota"]:
                    continue
                new_gpus = gpus + c["gpus"]
                if new_gpus > max_gpus:
                    continue
                new_cost = cost + c["cost"]
                existing = expanded.get(new_gpus)
                if existing is None or new_cost < existing[0]:
                    expanded[new_gpus] = (new_cost, {**pools, st: c})
        frontier = {}
        best_cost: Fraction | None = None
        for gpus in sorted(expanded):
            cost = expanded[gpus][0]
            if best_cost is None or cost < best_cost:
                frontier[gpus] = expanded[gpus]
                best_cost = cost
        if not frontier:
            return fallback
    best = min(frontier.items(), key=lambda item: (item[1][0], item[0]))
    return best[1][1]


def colocated_plan(
    raw: Any,
    p: str,
    scenarios: list[dict[str, Any]],
    utilization: Fraction,
    ha: bool,
    hours: Fraction,
) -> dict[str, Any]:
    data = obj(raw, p, ("instance", "hourly_usd", "gpus", "max_replicas", "units_per_second"))
    c = parse_common(data, p)
    rates = obj(data["units_per_second"], f"{p}.units_per_second", STAGES)
    capacity = {st: num(rates[st], f"{p}.units_per_second.{st}", positive=True) for st in STAGES}
    # CPU tokenization and GPU work can overlap; encoding, prefill, and decode
    # share the GPUs of a colocated replica.
    occupancy = {
        s["name"]: max(
            s["loads"]["tokenize"] / capacity["tokenize"],
            sum((s["loads"][st] / capacity[st] for st in STAGES if st != "tokenize"), Fraction(0)),
        )
        for s in scenarios
    }
    peak_name = max(occupancy, key=lambda name: occupancy[name])
    peak = occupancy[peak_name]
    base, spare = pool_size(peak, Fraction(1), utilization, ha)
    total = base + spare
    return {
        "instance": c["instance"],
        "capacity_replicas": base,
        "spare_replicas": spare,
        "replicas": total,
        "max_replicas": c["max_replicas"],
        "gpus": total * c["gpus"],
        "cost": total * c["hourly"] * hours,
        "peak_utilization": display(peak / total if total else Fraction(0)),
        "within_quota": total <= c["max_replicas"],
        "peak_scenario": peak_name,
    }


def evaluate(data: Any) -> dict[str, Any]:
    root = obj(
        data,
        "input",
        (
            "currency",
            "hours_per_month",
            "target_utilization",
            "high_availability",
            "monthly_budget_usd",
            "allowed_locations",
            "average_requests_per_second",
            "scenarios",
            "clouds",
        ),
        ("note",),
    )
    if root["currency"] != "USD":
        raise InputError("currency: only USD is supported")
    hours = num(root["hours_per_month"], "hours_per_month", positive=True, maximum=744)
    utilization = ratio(root["target_utilization"], "target_utilization", positive=True)
    ha = root["high_availability"]
    if not isinstance(ha, bool):
        raise InputError("high_availability: expected a boolean")
    budget = num(root["monthly_budget_usd"], "monthly_budget_usd")
    allowed = [ident(x, f"allowed_locations[{i}]") for i, x in enumerate(array(root["allowed_locations"], "allowed_locations"))]
    scenarios, peaks = scenario_loads(root["scenarios"])
    avg_rps = num(root["average_requests_per_second"], "average_requests_per_second")
    max_rps = max(s["rps"] for s in scenarios)
    if avg_rps > max_rps:
        raise InputError("average_requests_per_second: cannot exceed the highest scenario request rate")
    monthly_requests = avg_rps * hours * 3600

    plans: list[dict[str, Any]] = []
    seen_clouds: set[str] = set()
    for i, item in enumerate(array(root["clouds"], "clouds")):
        p = f"clouds[{i}]"
        cloud = obj(
            item,
            p,
            (
                "provider",
                "region",
                "location",
                "max_gpus",
                "transfer_usd_per_million_requests",
                "colocated",
                "disaggregated",
            ),
        )
        provider = cloud["provider"]
        if provider not in PROVIDERS:
            raise InputError(f"{p}.provider: expected one of {', '.join(PROVIDERS)}")
        region = ident(cloud["region"], f"{p}.region")
        location = ident(cloud["location"], f"{p}.location")
        cloud_id = f"{provider}/{region}"
        if cloud_id in seen_clouds:
            raise InputError(f"{p}: duplicate cloud region '{cloud_id}'")
        seen_clouds.add(cloud_id)
        max_gpus = integer(cloud["max_gpus"], f"{p}.max_gpus")
        transfer_rate = num(cloud["transfer_usd_per_million_requests"], f"{p}.transfer_usd_per_million_requests")
        disagg = obj(cloud["disaggregated"], f"{p}.disaggregated", STAGES)

        colocated = colocated_plan(cloud["colocated"], f"{p}.colocated", scenarios, utilization, ha, hours)
        candidates = {
            st: stage_pool(
                disagg[st],
                f"{p}.disaggregated.{st}",
                st,
                peaks[st]["load"],
                utilization,
                ha,
                hours,
            )
            for st in STAGES
        }
        pools = select_disaggregated(candidates, max_gpus)
        for architecture, selected, transfer in (
            ("colocated", {"combined": colocated}, Fraction(0)),
            ("disaggregated", pools, monthly_requests * transfer_rate / 1_000_000),
        ):
            compute = sum((pool["cost"] for pool in selected.values()), Fraction(0))
            total = compute + transfer
            gpus = sum(pool["gpus"] for pool in selected.values())
            violations = []
            if location not in allowed:
                violations.append(f"location '{location}' is not allowed")
            for name, pool in selected.items():
                if not pool["within_quota"]:
                    violations.append(
                        f"{name}: {pool['replicas']} replicas required, maximum is {pool['max_replicas']}"
                    )
            if gpus > max_gpus:
                violations.append(f"{gpus} GPUs required, quota is {max_gpus}")
            if total > budget:
                violations.append(f"monthly cost exceeds budget of USD {money(budget)}")
            serialized = {}
            for name, pool in selected.items():
                entry = {k: v for k, v in pool.items() if k != "cost"}
                entry["monthly_cost_usd"] = money(pool["cost"])
                serialized[name] = entry
            plans.append(
                {
                    "id": f"{cloud_id}/{architecture}",
                    "provider": provider,
                    "region": region,
                    "location": location,
                    "architecture": architecture,
                    "eligible": not violations,
                    "violations": violations,
                    "gpus": gpus,
                    "compute_monthly_usd": money(compute),
                    "transfer_monthly_usd": money(transfer),
                    "total_monthly_usd": money(total),
                    "cost_per_million_requests_usd": money(total / monthly_requests * 1_000_000)
                    if monthly_requests
                    else None,
                    "pools": serialized,
                    "_cost": total,
                }
            )

    by_id = {plan["id"]: plan for plan in plans}
    for plan in plans:
        baseline = by_id[f"{plan['provider']}/{plan['region']}/colocated"]
        plan["savings_vs_same_cloud_colocated_usd"] = None
        plan["savings_vs_same_cloud_colocated_pct"] = None
        if plan["architecture"] == "disaggregated":
            diff = baseline["_cost"] - plan["_cost"]
            plan["savings_vs_same_cloud_colocated_usd"] = ("-" if diff < 0 and money(-diff) != "0.00" else "") + money(abs(diff))
            if baseline["_cost"] > 0:
                plan["savings_vs_same_cloud_colocated_pct"] = round(float(diff / baseline["_cost"] * 100), 2)

    eligible = sorted((p for p in plans if p["eligible"]), key=lambda p: (p["_cost"], p["gpus"], p["id"]))
    for plan in plans:
        del plan["_cost"]

    recommendation = eligible[0]["id"] if eligible else None
    return {
        "currency": "USD",
        "status": "OK" if eligible else "NO_ELIGIBLE_PLAN",
        "recommendation": recommendation,
        "eligible_ranking": [p["id"] for p in eligible],
        "peak_stage_loads": {
            st: {"load": display(peaks[st]["load"]), "unit": STAGE_UNITS[st], "scenario": peaks[st]["scenario"]}
            for st in STAGES
        },
        "plans": plans,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = ["# Multimodal Inference Capacity Plan", "", f"Status: **{report['status']}**", ""]
    if report["recommendation"]:
        lines.extend([f"Recommended plan: **{report['recommendation']}**", ""])
    else:
        lines.extend(["No plan satisfies every residency, capacity, and budget constraint.", ""])
    lines.extend(
        [
            "## Peak Load by Stage",
            "",
            "| Stage | Peak load | Unit | Scenario |",
            "|---|---:|---|---|",
        ]
    )
    for stage, peak in report["peak_stage_loads"].items():
        lines.append(f"| {stage} | {peak['load']:,.2f} | {peak['unit']} | {peak['scenario']} |")
    lines.extend(
        [
            "",
            "## Deployment Options",
            "",
            "| Plan | Eligible | GPUs | Transfer (USD/month) | Total (USD/month) | Constraints |",
            "|---|---|---:|---:|---:|---|",
        ]
    )
    for plan in report["plans"]:
        lines.append(
            f"| {plan['id']} | {'yes' if plan['eligible'] else 'no'} | {plan['gpus']} | "
            f"{float(plan['transfer_monthly_usd']):,.2f} | {float(plan['total_monthly_usd']):,.2f} | "
            f"{'; '.join(plan['violations']) or 'none'} |"
        )
    if report["recommendation"]:
        chosen = next(p for p in report["plans"] if p["id"] == report["recommendation"])
        lines.extend(
            [
                "",
                "## Recommended Pool Sizes",
                "",
                "| Pool | Instance | Capacity replicas | Spare replicas | Peak utilization |",
                "|---|---|---:|---:|---:|",
            ]
        )
        for name, pool in chosen["pools"].items():
            lines.append(
                f"| {name} | {pool['instance']} | {pool['capacity_replicas']} | {pool['spare_replicas']} | "
                f"{pool['peak_utilization'] * 100:.1f}% |"
            )
    return "\n".join(lines) + "\n"


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise InputError(f"duplicate JSON key '{key}'")
        result[key] = value
    return result


def _reject_constant(value: str) -> Any:
    raise InputError(f"non-finite JSON number '{value}'")


def load_input(path: Path) -> Any:
    try:
        return json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except InputError:
        raise
    except (ValueError, RecursionError) as exc:
        raise InputError(f"invalid JSON: {exc}") from exc


def same_file(a: Path, b: Path) -> bool:
    if a.resolve() == b.resolve():
        return True
    try:
        return a.exists() and b.exists() and a.samefile(b)
    except OSError:
        return False


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Multi-cloud multimodal inference capacity and cost planner")
    parser.add_argument("--input", type=Path, required=True, help="Path to workload and cloud capacity JSON")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown", help="Stdout output format")
    parser.add_argument("--json-out", type=Path, help="Optional path to write the JSON report")
    parser.add_argument("--fail-if-none", action="store_true", help="Exit 2 if no deployment plan is eligible")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        report = evaluate(load_input(args.input))
        if args.json_out:
            if same_file(args.input, args.json_out):
                raise InputError("--json-out must not overwrite the input file")
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    except (InputError, OSError, UnicodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if args.format == "json":
        print(json.dumps(report, indent=2, allow_nan=False))
    else:
        print(render_markdown(report), end="")
    if args.fail_if_none and report["status"] != "OK":
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
