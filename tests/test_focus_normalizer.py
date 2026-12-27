#!/usr/bin/env python3
"""Unit test suite for Multi-Cloud AI FinOps FOCUS 1.2 Normalizer."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import focus_ai_normalizer as fan  # noqa: E402


class TestFocusAiNormalizer(unittest.TestCase):
    def setUp(self) -> None:
        self.examples = ROOT / "examples"
        self.budgets = json.loads((self.examples / "multicloud_budgets.json").read_text(encoding="utf-8"))
        self.records = fan.load_all_usage(
            azure_path=self.examples / "azure_ai_usage.csv",
            gcp_path=self.examples / "gcp_vertex_usage.csv",
            huawei_path=self.examples / "huawei_modelarts_usage.csv",
        )
        self.report = fan.build_report(self.records, self.budgets)

    def test_normalizes_all_three_cloud_providers(self) -> None:
        providers = {r.ProviderName for r in self.records}
        self.assertEqual(providers, {"Azure", "GCP", "HuaweiCloud"})
        self.assertEqual(len(self.records), 22)

    def test_focus_1_2_schema_fields_present(self) -> None:
        required_fields = {
            "ChargePeriodStart",
            "ProviderName",
            "ServiceName",
            "BillingCurrency",
            "EffectiveCost",
            "Tags",
            "x_Model",
            "x_InputTokens",
            "x_OutputTokens",
            "x_GpuHours",
            "x_UtilizationPct",
            "x_IsUntagged",
            "x_IsIdleGpu",
        }
        required_tags = {"cost_center", "ai_workload", "owner_team", "environment"}
        for rec in self.report["normalized_records"]:
            self.assertTrue(required_fields.issubset(rec.keys()))
            self.assertEqual(rec["BillingCurrency"], "USD")
            self.assertTrue(required_tags.issubset(rec["Tags"].keys()))

    def test_untagged_spend_detected_across_clouds(self) -> None:
        untagged = self.report["untagged_records"]
        self.assertEqual(len(untagged), 2)
        untagged_providers = {r["ProviderName"] for r in untagged}
        self.assertEqual(untagged_providers, {"Azure", "HuaweiCloud"})
        self.assertAlmostEqual(self.report["summary"]["untagged_spend_usd"], 179.60, places=2)

    def test_idle_gpu_waste_detected(self) -> None:
        idle = self.report["idle_gpu_records"]
        self.assertEqual(len(idle), 3)
        self.assertAlmostEqual(self.report["summary"]["idle_gpu_spend_usd"], 477.00, places=2)

    def test_budget_breach_and_critical_statuses(self) -> None:
        eval_by_cc = {ev["cost_center"]: ev for ev in self.report["budget_evaluations"]}
        self.assertEqual(eval_by_cc["cc-1010"]["status"], "BREACH")
        self.assertEqual(eval_by_cc["cc-2040"]["status"], "CRITICAL")
        self.assertEqual(eval_by_cc["cc-3080"]["status"], "CRITICAL")
        self.assertEqual(eval_by_cc["untagged"]["status"], "UNTAGGED")

    def test_leave_one_out_three_sigma_anomaly_flagged(self) -> None:
        anomalies = self.report["anomalies"]
        self.assertGreaterEqual(len(anomalies), 1)
        cc1010_spikes = [a for a in anomalies if a["cost_center"] == "cc-1010" and a["date"] == "2026-12-06"]
        self.assertEqual(len(cc1010_spikes), 1)
        self.assertGreater(cc1010_spikes[0]["z_score"], 3.0)

    def test_zero_stdev_spike_emits_null_z_score_and_strict_json(self) -> None:
        synthetic = [
            fan.FocusAiRecord(
                ChargePeriodStart=f"2026-12-0{day}",
                ProviderName="Azure",
                ServiceName="Azure OpenAI",
                BillingCurrency="USD",
                EffectiveCost=100.0 if day < 4 else 500.0,
                Tags={"cost_center": "cc-9000", "ai_workload": "test", "owner_team": "platform", "environment": "prod"},
                x_Model="gpt-4o",
                x_InputTokens=1000,
                x_OutputTokens=500,
                x_GpuHours=0.0,
                x_UtilizationPct=0.0,
                x_IsUntagged=False,
                x_IsIdleGpu=False,
            )
            for day in (1, 2, 3, 4)
        ]
        anomalies = fan.detect_anomalies(synthetic)
        self.assertEqual(len(anomalies), 1)
        self.assertIsNone(anomalies[0]["z_score"])
        serialized = json.dumps(anomalies, allow_nan=False)
        self.assertIn('"z_score": null', serialized)

    def test_dynamic_idle_threshold_heading(self) -> None:
        report = fan.build_report(self.records, self.budgets, idle_threshold_pct=20.0)
        md = fan.render_markdown(report)
        self.assertIn("## Idle GPU Capacity Waste (<20% Utilization)", md)

    def test_markdown_and_json_report_outputs(self) -> None:
        md = fan.render_markdown(self.report)
        self.assertIn("# Multi-Cloud AI FinOps Executive Chargeback Report", md)
        self.assertIn("cc-1010", md)
        self.assertIn("BREACH", md)
        self.assertIn("HuaweiCloud", md)

        with tempfile.TemporaryDirectory() as tmpdir:
            json_out = Path(tmpdir) / "report.json"
            md_out = Path(tmpdir) / "report.md"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = fan.main(
                    [
                        "--azure",
                        str(self.examples / "azure_ai_usage.csv"),
                        "--gcp",
                        str(self.examples / "gcp_vertex_usage.csv"),
                        "--huawei",
                        str(self.examples / "huawei_modelarts_usage.csv"),
                        "--budgets",
                        str(self.examples / "multicloud_budgets.json"),
                        "--json-out",
                        str(json_out),
                        "--markdown-out",
                        str(md_out),
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertTrue(json_out.exists())
            self.assertTrue(md_out.exists())
            raw_json = json_out.read_text(encoding="utf-8")
            self.assertNotIn("Infinity", raw_json)
            self.assertNotIn("NaN", raw_json)
            parsed = json.loads(raw_json)
            self.assertEqual(parsed["schema"], "FinOps-FOCUS-1.2-AI-Extensions")

    def test_fail_on_breach_returns_exit_code_two(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = fan.main(
                [
                    "--azure",
                    str(self.examples / "azure_ai_usage.csv"),
                    "--gcp",
                    str(self.examples / "gcp_vertex_usage.csv"),
                    "--huawei",
                    str(self.examples / "huawei_modelarts_usage.csv"),
                    "--budgets",
                    str(self.examples / "multicloud_budgets.json"),
                    "--fail-on-breach",
                ]
            )
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
