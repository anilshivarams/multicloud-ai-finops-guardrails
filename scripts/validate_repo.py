#!/usr/bin/env python3
"""Automated repository validator for Multi-Cloud AI FinOps Guardrails."""

from __future__ import annotations

import ast
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

NON_TARGET_SCOPE_TERMS = ("aws", "bedrock", "sagemaker", "opa", "rego")
DISALLOWED_ISO_IDS = ("A.8.2", "A.6.2.4", "A.10.2")
REQUIRED_ISO_IDS = ("A.6.2.5", "A.6.2.8", "A.9.2", "A.9.3", "A.10.3")
GENERIC_SECRET_PATTERNS = (
    ("AWS Access Key ID", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("Private Key Block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("GitHub Personal Access Token", re.compile(r"ghp_[A-Za-z0-9]{20,}")),
    ("API Secret Token", re.compile(r"sk-[A-Za-z0-9]{20,}")),
)


def check_json_files(errors: list[str]) -> int:
    json_files = sorted(ROOT.rglob("*.json"))
    if len(json_files) < 3:
        errors.append(f"Expected at least 3 JSON files, found {len(json_files)}")
    for path in json_files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"Invalid JSON in {path.relative_to(ROOT)}: {exc}")
            continue
        if path.name == "require-ai-cost-allocation-tags.json":
            props = data.get("properties", {})
            for req in ("displayName", "policyRule", "parameters", "metadata"):
                if req not in props:
                    errors.append(f"{path.name}: missing properties.{req}")
        elif path.name == "modelarts-quota-and-tag-policy.json":
            allowed_keys = {"Version", "Statement"}
            extra_keys = set(data.keys()) - allowed_keys
            if extra_keys:
                errors.append(f"{path.name}: Huawei Cloud SCP v5.0 disallows top-level keys {sorted(extra_keys)}")
            if data.get("Version") != "5.0":
                errors.append(f"{path.name}: expected Version '5.0'")
            statements = data.get("Statement")
            if not isinstance(statements, list) or not statements:
                errors.append(f"{path.name}: missing non-empty Statement list")
            else:
                null_tag_keys: set[str] = set()
                for stmt in statements:
                    cond = stmt.get("Condition", {})
                    if "ForAnyValue:StringNotEquals" in cond:
                        errors.append(f"{path.name}: inverted ForAnyValue:StringNotEquals condition is disallowed")
                    null_cond = cond.get("Null", {})
                    if isinstance(null_cond, dict):
                        null_tag_keys.update(null_cond.keys())
                for req_tag in (
                    "g:RequestTag/cost_center",
                    "g:RequestTag/ai_workload",
                    "g:RequestTag/owner_team",
                    "g:RequestTag/environment",
                ):
                    if req_tag not in null_tag_keys:
                        errors.append(f"{path.name}: missing Null condition for '{req_tag}'")
        elif path.name == "inference_capacity.json":
            if str(ROOT / "scripts") not in sys.path:
                sys.path.insert(0, str(ROOT / "scripts"))
            from inference_capacity_planner import InputError, evaluate, load_input

            try:
                evaluate(load_input(path))
            except InputError as exc:
                errors.append(f"{path.relative_to(ROOT)}: {exc}")
        elif path.name == "multicloud_budgets.json":
            if "cost_centers" not in data or not data["cost_centers"]:
                errors.append(f"{path.name}: missing cost_centers")
    return len(json_files)


def check_yaml_files(errors: list[str]) -> int:
    yaml_files = sorted(list(ROOT.rglob("*.yaml")) + list(ROOT.rglob("*.yml")))
    if len(yaml_files) < 3:
        errors.append(f"Expected at least 3 YAML files, found {len(yaml_files)}")
    try:
        import yaml  # type: ignore
    except ImportError:
        yaml = None
    for path in yaml_files:
        text = path.read_text(encoding="utf-8")
        if "\t" in text:
            errors.append(f"{path.relative_to(ROOT)}: contains tab indentation")
        parsed = None
        if yaml is not None:
            try:
                parsed = yaml.safe_load(text)
                if not isinstance(parsed, dict):
                    errors.append(f"{path.relative_to(ROOT)}: root YAML node must be a mapping")
            except Exception as exc:
                errors.append(f"Invalid YAML in {path.relative_to(ROOT)}: {exc}")
        elif ":" not in text:
            errors.append(f"{path.relative_to(ROOT)}: invalid YAML structure")

        if path.name == "org-policy-vertex-region-and-labels.yaml":
            if "resource.service ==" in text:
                errors.append(f"{path.name}: invalid GCP Org Policy v2 CEL 'resource.service =='")
            if "apiVersion:" in text or "kind:" in text:
                errors.append(f"{path.name}: must be native gcloud org-policies set-policy YAML (name + spec only)")
            if "resource.matchTag(" not in text:
                errors.append(f"{path.name}: expected Resource Manager tag CEL 'resource.matchTag('")
            if isinstance(parsed, dict) and set(parsed.keys()) != {"name", "spec"}:
                errors.append(f"{path.name}: expected root keys {{'name', 'spec'}}, got {sorted(parsed.keys())}")
        elif path.name == "vertex-label-contract.yaml":
            for token in ("aiplatform.googleapis.com", "cost_center", "ai_workload", "owner_team", "environment"):
                if token not in text:
                    errors.append(f"{path.name}: missing required token '{token}'")
    return len(yaml_files)


def check_python_files(errors: list[str]) -> int:
    py_files = sorted(ROOT.rglob("*.py"))
    for path in py_files:
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:
            errors.append(f"Python syntax error in {path.relative_to(ROOT)}: {exc}")
    return len(py_files)


def check_terraform_files(errors: list[str]) -> int:
    tf_files = sorted(ROOT.rglob("*.tf"))
    if len(tf_files) < 6:
        errors.append(f"Expected at least 6 Terraform files, found {len(tf_files)}")
    combined = ""
    for path in tf_files:
        text = path.read_text(encoding="utf-8")
        combined += "\n" + text
        if text.count("{") != text.count("}"):
            errors.append(f"{path.relative_to(ROOT)}: unbalanced curly braces")
        if re.search(r"^\s*interval\s*=", text, flags=re.MULTILINE):
            errors.append(f"{path.relative_to(ROOT)}: deprecated bare 'interval =' attribute found")
    for req_pattern, label in [
        (r"azurerm_consumption_budget_subscription", "Azure consumption budget resource"),
        (r"google_billing_budget", "GCP billing budget resource"),
        (r"huaweicloud_ces_alarmrule", "Huawei Cloud CES alarm rule resource"),
    ]:
        if not re.search(req_pattern, combined):
            errors.append(f"Terraform missing required resource: {label}")
    return len(tf_files)


def check_example_csvs(errors: list[str]) -> int:
    expected = {
        "azure_ai_usage.csv": {"date", "service", "cost_center", "ai_workload", "owner_team", "effective_cost_usd"},
        "gcp_vertex_usage.csv": {"usage_date", "service_name", "label_cost_center", "label_ai_workload", "cost_usd"},
        "huawei_modelarts_usage.csv": {"bill_date", "cloud_service", "tag_cost_center", "tag_ai_workload", "effective_amount_usd"},
    }
    count = 0
    for filename, req_cols in expected.items():
        path = ROOT / "examples" / filename
        if not path.exists():
            errors.append(f"Missing example CSV: examples/{filename}")
            continue
        count += 1
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            headers = set(reader.fieldnames or [])
            missing = req_cols - headers
            if missing:
                errors.append(f"examples/{filename}: missing columns {sorted(missing)}")
            rows = list(reader)
            if not rows:
                errors.append(f"examples/{filename}: contains zero data rows")
    return count


def check_docs_and_hygiene(errors: list[str]) -> None:
    required_files = [
        ROOT / "README.md",
        ROOT / "LICENSE",
        ROOT / ".gitignore",
        ROOT / ".github" / "workflows" / "ci.yml",
        ROOT / "policies" / "gcp" / "org-policy-vertex-region-and-labels.yaml",
        ROOT / "policies" / "gcp" / "vertex-label-contract.yaml",
        ROOT / "docs" / "architecture.md",
        ROOT / "docs" / "focus-taxonomy-and-tagging.md",
        ROOT / "docs" / "governance-iso42001-itil4.md",
        ROOT / "docs" / "field-implementation-patterns.md",
        ROOT / "docs" / "inference-capacity-planning.md",
        ROOT / "examples" / "inference_capacity.json",
    ]
    for path in required_files:
        if not path.exists():
            errors.append(f"Missing required file: {path.relative_to(ROOT)}")

    gov_path = ROOT / "docs" / "governance-iso42001-itil4.md"
    if gov_path.exists():
        gov_text = gov_path.read_text(encoding="utf-8")
        for iso_id in REQUIRED_ISO_IDS:
            if iso_id not in gov_text:
                errors.append(f"docs/governance-iso42001-itil4.md missing ISO/IEC 42001:2023 ID {iso_id}")
        if "AI system recording of event logs" not in gov_text:
            errors.append("docs/governance-iso42001-itil4.md must use exact A.6.2.8 title 'AI system recording of event logs'")
        if "ITIL 4" not in gov_text:
            errors.append("docs/governance-iso42001-itil4.md must reference ITIL 4")

    scope_patterns = [
        (term, re.compile(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", re.IGNORECASE))
        for term in NON_TARGET_SCOPE_TERMS
    ]

    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        if any(part in {".git", "__pycache__"} for part in path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel = path.relative_to(ROOT)
        if "\u2014" in text or "\u2013" in text:
            errors.append(f"{rel}: contains prohibited em dash or en dash")
        if path.name != "validate_repo.py":
            for bad_iso in DISALLOWED_ISO_IDS:
                if bad_iso in text:
                    errors.append(f"{rel}: contains unverified ISO/IEC 42001 ID '{bad_iso}'")
            for label, secret_re in GENERIC_SECRET_PATTERNS:
                if secret_re.search(text):
                    errors.append(f"{rel}: matches generic secret pattern '{label}'")
            for term, pattern in scope_patterns:
                if pattern.search(text):
                    errors.append(f"{rel}: contains non-target scope term '{term}'")


def main() -> int:
    errors: list[str] = []
    json_count = check_json_files(errors)
    yaml_count = check_yaml_files(errors)
    py_count = check_python_files(errors)
    tf_count = check_terraform_files(errors)
    csv_count = check_example_csvs(errors)
    check_docs_and_hygiene(errors)
    if errors:
        print("VALIDATION FAILED:")
        for err in errors:
            print(f"  - {err}")
        return 1
    print(
        f"VALIDATION PASSED: {json_count} JSON, {yaml_count} YAML, {py_count} Python, "
        f"{tf_count} Terraform, {csv_count} CSV files, and all governance/hygiene checks OK."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
