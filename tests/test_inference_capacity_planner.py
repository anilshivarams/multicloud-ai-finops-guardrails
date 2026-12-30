#!/usr/bin/env python3
"""Unit tests for the multi-cloud inference capacity planner."""

from __future__ import annotations

import contextlib
import copy
import io
import itertools
import json
import random
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import inference_capacity_planner as planner  # noqa: E402


def option(instance: str, price: float, gpus: int, capacity: float, maximum: int = 100) -> dict:
    return {
        "instance": instance,
        "hourly_usd": price,
        "gpus": gpus,
        "max_replicas": maximum,
        "units_per_second": capacity,
    }


def fixture() -> dict:
    return {
        "currency": "USD",
        "hours_per_month": 100,
        "target_utilization": 1,
        "high_availability": False,
        "monthly_budget_usd": 100000,
        "allowed_locations": ["europe"],
        "average_requests_per_second": 5,
        "scenarios": [
            {
                "name": "base",
                "requests_per_second": 10,
                "prompt_tokens_per_request": 100,
                "prompt_cache_hit_fraction": 0.5,
                "images_per_request": 2,
                "image_cache_hit_fraction": 0.5,
                "output_tokens_per_request": 20,
            }
        ],
        "clouds": [
            {
                "provider": "Azure",
                "region": "azure-eu",
                "location": "europe",
                "max_gpus": 100,
                "transfer_usd_per_million_requests": 2,
                "colocated": {
                    "instance": "combined",
                    "hourly_usd": 10,
                    "gpus": 4,
                    "max_replicas": 100,
                    "units_per_second": {"tokenize": 500, "encode": 10, "prefill": 500, "decode": 200},
                },
                "disaggregated": {
                    "tokenize": [option("cpu", 1, 0, 500)],
                    "encode": [option("encoder", 1, 1, 10)],
                    "prefill": [option("prefill", 2, 2, 500)],
                    "decode": [option("decode", 2, 2, 200)],
                },
            }
        ],
    }


def get_plan(report: dict, architecture: str = "disaggregated", provider: str = "Azure") -> dict:
    return next(p for p in report["plans"] if p["architecture"] == architecture and p["provider"] == provider)


class TestInferenceCapacityPlanner(unittest.TestCase):
    def setUp(self) -> None:
        self.data = fixture()
        self.cloud = self.data["clouds"][0]
        self.scenario = self.data["scenarios"][0]

    def test_cache_hits_reduce_only_reusable_work(self) -> None:
        report = planner.evaluate(self.data)
        loads = {k: v["load"] for k, v in report["peak_stage_loads"].items()}
        self.assertEqual(loads, {"tokenize": 1000, "encode": 10, "prefill": 500, "decode": 200})

    def test_costs_include_disaggregated_transfer(self) -> None:
        report = planner.evaluate(self.data)
        dis = get_plan(report)
        col = get_plan(report, "colocated")
        # tokenize 2 x $1 + encode $1 + prefill $2 + decode $2 = $7/hour.
        self.assertEqual(dis["compute_monthly_usd"], "700.00")
        # 5 requests/s * 100 h * 3600 = 1.8 million requests at $2/million.
        self.assertEqual(dis["transfer_monthly_usd"], "3.60")
        self.assertEqual(dis["total_monthly_usd"], "703.60")
        # Colocated GPU occupancy: 1 + 1 + 1 = 3 replicas at $10/hour.
        self.assertEqual(col["pools"]["combined"]["replicas"], 3)
        self.assertEqual(col["gpus"], 12)
        self.assertEqual(col["total_monthly_usd"], "3000.00")
        self.assertEqual(col["transfer_monthly_usd"], "0.00")
        self.assertEqual(dis["savings_vs_same_cloud_colocated_usd"], "2296.40")
        self.assertEqual(report["recommendation"], dis["id"])

    def test_can_recommend_colocated_when_transfer_is_expensive(self) -> None:
        self.cloud["transfer_usd_per_million_requests"] = 2000
        report = planner.evaluate(self.data)
        dis = get_plan(report)
        self.assertEqual(report["recommendation"], "Azure/azure-eu/colocated")
        self.assertEqual(dis["savings_vs_same_cloud_colocated_usd"], "-1300.00")
        self.assertLess(dis["savings_vs_same_cloud_colocated_pct"], 0)

    def test_each_stage_uses_its_own_peak_scenario(self) -> None:
        other = copy.deepcopy(self.scenario)
        other.update(name="images", images_per_request=8, output_tokens_per_request=0)
        self.data["scenarios"].append(other)
        report = planner.evaluate(self.data)
        peaks = report["peak_stage_loads"]
        self.assertEqual(peaks["encode"]["scenario"], "images")
        self.assertEqual(peaks["decode"]["scenario"], "base")
        pools = get_plan(report)["pools"]
        self.assertEqual(pools["encode"]["capacity_replicas"], 4)
        self.assertEqual(pools["decode"]["capacity_replicas"], 1)

    def test_headroom_and_spare_replicas(self) -> None:
        self.data["target_utilization"] = 0.5
        self.data["high_availability"] = True
        report = planner.evaluate(self.data)
        pool = get_plan(report)["pools"]["tokenize"]
        self.assertEqual((pool["capacity_replicas"], pool["spare_replicas"], pool["replicas"]), (4, 1, 5))
        col = get_plan(report, "colocated")["pools"]["combined"]
        self.assertEqual((col["capacity_replicas"], col["spare_replicas"]), (6, 1))

    def test_decimal_boundary_does_not_add_extra_replica(self) -> None:
        self.assertEqual(planner.pool_size(Fraction("0.3"), Fraction(1), Fraction("0.1"), False), (3, 0))

    def test_text_only_workload_needs_no_encoder(self) -> None:
        self.scenario["images_per_request"] = 0
        self.data["high_availability"] = True
        pool = get_plan(planner.evaluate(self.data))["pools"]["encode"]
        self.assertEqual(pool["replicas"], 0)
        self.assertEqual(pool["gpus"], 0)

    def test_zero_traffic_costs_nothing(self) -> None:
        self.scenario["requests_per_second"] = 0
        self.data["average_requests_per_second"] = 0
        self.data["high_availability"] = True
        report = planner.evaluate(self.data)
        for plan in report["plans"]:
            self.assertEqual(plan["total_monthly_usd"], "0.00")
            self.assertIsNone(plan["cost_per_million_requests_usd"])
        json.dumps(report, allow_nan=False)

    def test_cheaper_region_outside_allowed_locations_is_excluded(self) -> None:
        other = copy.deepcopy(self.cloud)
        other.update(provider="GCP", region="gcp-other", location="other")
        other["colocated"]["hourly_usd"] = 0.01
        self.data["clouds"].append(other)
        report = planner.evaluate(self.data)
        excluded = get_plan(report, "colocated", "GCP")
        self.assertFalse(excluded["eligible"])
        self.assertIn("is not allowed", excluded["violations"][0])
        self.assertTrue(report["recommendation"].startswith("Azure/"))

    def test_budget_is_inclusive_and_checked_before_rounding(self) -> None:
        self.cloud["transfer_usd_per_million_requests"] = 0
        self.data["monthly_budget_usd"] = 700
        self.assertTrue(get_plan(planner.evaluate(self.data))["eligible"])
        self.data["monthly_budget_usd"] = 699.999
        self.assertFalse(get_plan(planner.evaluate(self.data))["eligible"])

    def test_replica_quota_selects_another_instance(self) -> None:
        self.cloud["disaggregated"]["prefill"] = [
            option("small", 1, 1, 250, maximum=1),
            option("large", 3, 2, 500, maximum=2),
        ]
        pool = get_plan(planner.evaluate(self.data))["pools"]["prefill"]
        self.assertEqual(pool["instance"], "large")

    def test_gpu_quota_selects_gpu_efficient_combination(self) -> None:
        self.cloud["disaggregated"]["prefill"] = [
            option("cheap-many-gpus", 1, 4, 500),
            option("dearer-one-gpu", 3, 1, 500),
        ]
        self.assertEqual(get_plan(planner.evaluate(self.data))["pools"]["prefill"]["instance"], "cheap-many-gpus")
        self.cloud["max_gpus"] = 4  # encode 1 + prefill 1 + decode 2
        plan = get_plan(planner.evaluate(self.data))
        self.assertTrue(plan["eligible"])
        self.assertEqual(plan["gpus"], 4)
        self.assertEqual(plan["pools"]["prefill"]["instance"], "dearer-one-gpu")

    def test_optimizer_matches_exhaustive_search(self) -> None:
        rng = random.Random(30)
        for trial in range(40):
            data = fixture()
            cloud = data["clouds"][0]
            cloud["max_gpus"] = rng.randint(0, 15)
            for stage in planner.STAGES:
                cloud["disaggregated"][stage] = [
                    option(
                        f"{stage}-{i}",
                        rng.randint(1, 9),
                        0 if stage == "tokenize" else rng.randint(1, 3),
                        rng.choice([10, 100, 500, 1000]),
                        maximum=rng.choice([1, 5, 100]),
                    )
                    for i in range(3)
                ]
            expected = []
            choices = []
            _, peaks = planner.scenario_loads(data["scenarios"])
            for stage in planner.STAGES:
                choices.append(
                    planner.stage_pool(
                        cloud["disaggregated"][stage],
                        stage,
                        stage,
                        peaks[stage]["load"],
                        Fraction(1),
                        False,
                        Fraction(100),
                    )
                )
            for combo in itertools.product(*choices):
                if all(c["within_quota"] for c in combo) and sum(c["gpus"] for c in combo) <= cloud["max_gpus"]:
                    expected.append((sum(c["cost"] for c in combo), sum(c["gpus"] for c in combo)))
            actual = get_plan(planner.evaluate(data))
            with self.subTest(trial=trial):
                self.assertEqual(actual["eligible"], bool(expected))
                if expected:
                    cost, _ = min(expected)
                    self.assertEqual(actual["compute_monthly_usd"], planner.money(cost))
                    gpu_at_cost = min(g for c, g in expected if c == cost)
                    self.assertEqual(actual["gpus"], gpu_at_cost)

    def test_no_eligible_plan_reports_violations(self) -> None:
        self.cloud["max_gpus"] = 0
        self.cloud["colocated"]["max_replicas"] = 1
        report = planner.evaluate(self.data)
        self.assertEqual(report["status"], "NO_ELIGIBLE_PLAN")
        self.assertIsNone(report["recommendation"])
        self.assertEqual(report["eligible_ranking"], [])
        self.assertTrue(all(p["violations"] for p in report["plans"]))

    def test_tie_breaking_is_independent_of_cloud_order(self) -> None:
        other = copy.deepcopy(self.cloud)
        other.update(provider="GCP", region="gcp-eu")
        self.data["clouds"].append(other)
        first = planner.evaluate(self.data)["eligible_ranking"]
        self.data["clouds"].reverse()
        self.assertEqual(first, planner.evaluate(self.data)["eligible_ranking"])

    def test_invalid_values_are_rejected(self) -> None:
        cases = [
            ("prompt_cache_hit_fraction", 1.01),
            ("image_cache_hit_fraction", -0.1),
            ("requests_per_second", True),
            ("requests_per_second", "10"),
            ("requests_per_second", float("nan")),
            ("requests_per_second", float("inf")),
            ("prompt_tokens_per_request", 10**20),
            ("name", "bad|name"),
        ]
        for field, value in cases:
            data = fixture()
            data["scenarios"][0][field] = value
            with self.subTest(field=field, value=str(value)[:20]):
                with self.assertRaises(planner.InputError):
                    planner.evaluate(data)

    def test_invalid_structure_and_configuration_are_rejected(self) -> None:
        mutations = [
            lambda d: d.update(currency="EUR"),
            lambda d: d.update(scenarios=[]),
            lambda d: d.update(target_utilization=0),
            lambda d: d.update(high_availability="yes"),
            lambda d: d.update(average_requests_per_second=11),
            lambda d: d.update(typo=1),
            lambda d: d["scenarios"].append(copy.deepcopy(d["scenarios"][0])),
            lambda d: d["clouds"].append(copy.deepcopy(d["clouds"][0])),
            lambda d: d["clouds"][0].update(provider="Unknown"),
            lambda d: d["clouds"][0]["disaggregated"].pop("decode"),
            lambda d: d["clouds"][0]["disaggregated"]["tokenize"][0].update(gpus=1),
            lambda d: d["clouds"][0]["disaggregated"]["encode"][0].update(units_per_second=0),
            lambda d: d["clouds"][0].update(max_gpus=1.5),
        ]
        for i, mutate in enumerate(mutations):
            data = fixture()
            mutate(data)
            with self.subTest(case=i):
                with self.assertRaises(planner.InputError):
                    planner.evaluate(data)

    def run_cli(self, args: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = planner.main(args)
        return code, out.getvalue(), err.getvalue()

    def test_example_cli_and_json_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "nested" / "plan.json"
            code, out, err = self.run_cli(
                [
                    "--input",
                    str(ROOT / "examples" / "inference_capacity.json"),
                    "--json-out",
                    str(target),
                    "--fail-if-none",
                ]
            )
            self.assertEqual((code, err), (0, ""))
            report = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(report["recommendation"], "GCP/gcp-eu/disaggregated")
            self.assertIn(report["recommendation"], out)
            self.assertEqual({p["provider"] for p in report["plans"]}, {"Azure", "GCP", "HuaweiCloud"})

    def test_cli_exit_codes_and_malformed_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.json"
            self.data["monthly_budget_usd"] = 0
            source.write_text(json.dumps(self.data), encoding="utf-8")
            self.assertEqual(self.run_cli(["--input", str(source)])[0], 0)
            self.assertEqual(self.run_cli(["--input", str(source), "--fail-if-none"])[0], 2)
            for text in ('{"currency": "USD", "currency": "USD"}', '{"x": NaN}', "{broken"):
                source.write_text(text, encoding="utf-8")
                code, out, err = self.run_cli(["--input", str(source)])
                self.assertEqual(code, 1)
                self.assertEqual(out, "")
                self.assertIn("Error:", err)
            self.assertEqual(self.run_cli(["--input", str(Path(tmp) / "missing.json")])[0], 1)

    def test_cli_refuses_to_overwrite_input(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.json"
            original = json.dumps(self.data)
            source.write_text(original, encoding="utf-8")
            code, _, err = self.run_cli(["--input", str(source), "--json-out", str(source)])
            self.assertEqual(code, 1)
            self.assertIn("must not overwrite", err)
            self.assertEqual(source.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
