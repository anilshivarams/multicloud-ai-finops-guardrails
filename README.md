# Multi-Cloud AI FinOps Guardrails

Clean-room reference implementation of a **Multi-Cloud AI FinOps Control Plane** spanning **Azure (primary)**, **Google Cloud Platform (Vertex AI)**, and **Huawei Cloud (ModelArts)**. Combines cloud-native preventive policies, Terraform budget and utilization guardrails, a zero-dependency Python **FinOps FOCUS 1.2** normalizer and anomaly engine, and auditable **ISO/IEC 42001:2023** and **ITIL 4** governance mappings.

## Executive Value (CTO, VP Infrastructure, Head of Platform)

- **Stop untagged AI spend at provisioning time:** Native preventive policies (Azure Policy JSON, GCP Organization Policy YAML + label contract, Huawei Cloud SCP JSON) enforce `cost_center`, `ai_workload`, `owner_team`, and `environment` before workloads deploy.
- **Single pane of glass across clouds:** Normalizes heterogeneous token and GPU billing exports (Azure OpenAI / AI Foundry, GCP Vertex AI, Huawei Cloud ModelArts) into one **FinOps FOCUS 1.2** cost-center chargeback view.
- **Catch runaway spend and idle GPUs automatically:** Combines Terraform budget threshold alerts (70%, 90%, 100% actual/forecasted) with leave-one-out 3-sigma daily anomaly detection and <15% GPU utilization waste flagging.
- **Audit-ready governance:** Maps every technical control directly to **ISO/IEC 42001:2023** Annex A controls (`A.6.2.5`, `A.6.2.8`, `A.9.2`, `A.9.3`, `A.10.3`) and **ITIL 4** Service Financial Management and Capacity Management practices.

## Architecture

```mermaid
flowchart TB
    subgraph Preventive["Layer 1: Cloud-Native Preventive Guardrails"]
        AZP["Azure Policy JSON<br/>Mandatory FinOps Tags"]
        GCPP["GCP Org Policy YAML + Label Contract<br/>Approved Regions & Vertex Labels"]
        HWP["Huawei Cloud SCP JSON<br/>ModelArts Tags & GPU Flavor Caps"]
    end

    subgraph Budgets["Layer 2: Terraform Budget & Utilization Alerts"]
        AZB["Azure Consumption Budget<br/>70% / 90% Actual, 100% Forecast"]
        GCPB["GCP Billing Budget + Pub/Sub<br/>Vertex AI Service Scoped"]
        HWB["Huawei Cloud CES + SMN<br/>Idle (<15%) & Runaway (>=90%) GPU"]
    end

    subgraph FOCUS["Layer 3: Unified FinOps FOCUS 1.2 Normalizer (Python CLI)"]
        ING["Multi-Cloud CSV Ingestion<br/>Azure | GCP | Huawei Cloud"]
        NORM["FOCUS 1.2 Schema<br/>ProviderName, ServiceName, Tags,<br/>EffectiveCost, BillingCurrency, x_* Metrics"]
        DET["Budget Breaches + 3-Sigma Anomalies<br/>+ Untagged & Idle GPU Detection"]
        OUT["Executive Chargeback Report<br/>JSON + Markdown"]
    end

    AZP --> AZB --> ING
    GCPP --> GCPB --> ING
    HWP --> HWB --> ING
    ING --> NORM --> DET --> OUT
```

## Quickstart

Requires Python 3.11+ (zero third-party Python dependencies).

```bash
# 1. Validate policies, Terraform guardrails, CSV/JSON schemas, and repo hygiene
python3 scripts/validate_repo.py

# 2. Run the unit test suite
python3 -m unittest discover -s tests -v

# 3. Run the FOCUS 1.2 multi-cloud AI chargeback and anomaly CLI on synthetic sample data
python3 scripts/focus_ai_normalizer.py \
  --azure examples/azure_ai_usage.csv \
  --gcp examples/gcp_vertex_usage.csv \
  --huawei examples/huawei_modelarts_usage.csv \
  --budgets examples/multicloud_budgets.json
```

Optional CI gate mode: add `--fail-on-breach` to exit with code `2` whenever any cost center exceeds 100% of its monthly budget, or `--json-out out/report.json --markdown-out out/report.md` to persist artifacts.

## Multimodal Inference Capacity Planning

Before provisioning self-hosted inference, compare colocated serving with independently scaled tokenize, encode, prefill, and decode pools:

```bash
python3 scripts/inference_capacity_planner.py \
  --input examples/inference_capacity.json \
  --fail-if-none
```

The planner recommends the lowest-cost eligible architecture across all three clouds, including transfer costs, and excludes plans that violate data residency, replica limits, GPU quotas, or the monthly budget. It exits with code `2` under `--fail-if-none` when no plan is eligible and code `1` for invalid input. See [inference capacity planning](docs/inference-capacity-planning.md) for the model and its limitations, inspired by Cloudflare Workers AI's [TEPD disaggregation](https://blog.cloudflare.com/tepd-disaggregation/) (23 Dec 2026).

## Repository Structure

| Path | Purpose |
|---|---|
| `policies/azure/require-ai-cost-allocation-tags.json` | Azure Policy enforcing mandatory FinOps tags on Cognitive Services, AI Foundry, and AKS |
| `policies/gcp/org-policy-vertex-region-and-labels.yaml` | Native `gcloud org-policies set-policy` YAML restricting Vertex AI data-residency regions via Resource Manager tags |
| `policies/gcp/vertex-label-contract.yaml` | GCP Vertex AI FinOps label taxonomy and approved API allowlist contract |
| `policies/huawei/modelarts-quota-and-tag-policy.json` | Huawei Cloud Organization SCP v5.0 enforcing ModelArts tags and blocking non-prod high-cost GPUs |
| `terraform/azure-budget/` | `azurerm_consumption_budget_subscription` + Action Group alerts (70%, 90%, 100%) |
| `terraform/gcp-budget/` | `google_billing_budget` scoped to Vertex AI + Pub/Sub notification channel |
| `terraform/huawei-budget/` | `huaweicloud_ces_alarmrule` + SMN topic for idle and runaway ModelArts GPU pools |
| `scripts/focus_ai_normalizer.py` | Zero-dependency Python CLI normalizing Azure, GCP, and Huawei Cloud AI usage into FOCUS 1.2 schema |
| `scripts/inference_capacity_planner.py` | Multi-scenario capacity and cost planner comparing colocated and disaggregated multimodal inference |
| `scripts/validate_repo.py` | Automated CI validator for JSON, YAML, Python AST, Terraform hygiene, and governance rules |
| `examples/` | Clearly labeled synthetic multi-cloud AI usage CSVs and cost-center monthly budgets |
| `tests/test_focus_normalizer.py` | `unittest` suite covering FOCUS 1.2 normalization, budgets, 3-sigma anomalies, untagged & idle GPU spend |
| `tests/test_inference_capacity_planner.py` | Unit tests for cache-aware sizing, quota optimization, policy constraints, and CLI behavior |
| `docs/inference-capacity-planning.md` | Capacity model, architecture trade-offs, and rollout guidance for multimodal inference |
| `docs/architecture.md` | Multi-cloud AI FinOps control-plane architecture and operating cadence |
| `docs/focus-taxonomy-and-tagging.md` | Unified cross-cloud tagging contract and FinOps FOCUS 1.2 column mapping |
| `docs/governance-iso42001-itil4.md` | ISO/IEC 42001:2023 Annex A and ITIL 4 Financial & Capacity Management traceability |
| `docs/field-implementation-patterns.md` | Anonymized implementation patterns from large-scale multi-cloud platform governance |

## Note on Sample Data

All CSV usage records, cost-center IDs, budget figures, and inference capacity and pricing data in `examples/` are synthetic demonstration datasets created specifically for this clean-room reference repository.

## License

MIT License. See [LICENSE](LICENSE).

All views and reference patterns are personal, authored independently, and do not represent any employer.
