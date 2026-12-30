# Multi-Cloud AI FinOps Control Plane Architecture

Enterprise AI spend behaves differently from traditional VM or database infrastructure. Token-based inference bills can spike 5x in a single afternoon from a prompt regression or retry loop, while dedicated GPU pools on ModelArts or Vertex AI silently burn thousands of dollars per week at single-digit utilization.

This architecture establishes a three-layer FinOps control plane across **Azure (primary)**, **GCP (Vertex AI)**, and **Huawei Cloud (ModelArts)** using only native cloud controls and a portable Python normalization layer.

## Layer 1: Preventive Tagging & Quota Guardrails (Shift-Left)

Preventive controls run inside each cloud's native control plane so unallocated AI spend cannot be provisioned in the first place:

- **Azure (`policies/azure/require-ai-cost-allocation-tags.json`):** Custom Azure Policy scoped to `Microsoft.CognitiveServices/accounts`, `Microsoft.MachineLearningServices/workspaces`, and `Microsoft.ContainerService/managedClusters`. Rolls out in `Audit` mode for 14 days, then flips to `Deny` for production subscriptions.
- **GCP (`policies/gcp/org-policy-vertex-region-and-labels.yaml` + `policies/gcp/vertex-label-contract.yaml`):** Native `gcloud org-policies set-policy` YAML scoped to the AI workloads folder and conditioned via Resource Manager tag `resource.matchTag('ORG_ID/ai_platform', 'vertex-ai')` for data-residency enforcement, paired with a separate FinOps label and API governance contract for `cost_center`, `ai_workload`, `owner_team`, and `environment`.
- **Huawei Cloud (`policies/huawei/modelarts-quota-and-tag-policy.json`):** Native Organization Service Control Policy (SCP v5.0) denying ModelArts training job, inference service, notebook, and dedicated pool creation whenever any mandatory tag (`cost_center`, `ai_workload`, `owner_team`, `environment`) is missing, and blocking high-cost GPU flavors (`a100`, `h100`, `p4`) outside `environment=prod`.

## Layer 2: Real-Time Budget & Capacity Alerts (Terraform IaC)

Each cloud deploys automated alerting through Terraform:

| Cloud | Primary Resource | Thresholds / Trigger | Alert Target |
|---|---|---|---|
| **Azure** | `azurerm_consumption_budget_subscription` | 70% Actual, 90% Actual, 100% Forecasted | `azurerm_monitor_action_group` (email / webhook) |
| **GCP** | `google_billing_budget` (filtered to Vertex AI service ID + `cost_center` label) | 70% Current, 90% Current, 100% Forecasted | `google_pubsub_topic` (`schema_version = 1.0`) |
| **Huawei Cloud** | `huaweicloud_ces_alarmrule` (paired with BSS Enterprise Project budget) | `< 15%` avg GPU util for 3 hours (idle waste); `>= 90%` for 1 hour (runaway capacity) | `huaweicloud_smn_topic` |

## Layer 3: Unified FOCUS 1.2 Normalization, Chargeback & Anomaly Detection

Native billing exports differ across clouds (Azure Cost Management, GCP BigQuery Cloud Billing Export, Huawei Cloud BSS). `scripts/focus_ai_normalizer.py` ingests all three formats and produces:

1. **Unified FOCUS 1.2 Ledger:** Every record carries official FOCUS 1.2 columns (`ChargePeriodStart`, `ProviderName`, `ServiceName`, `BillingCurrency`, `EffectiveCost`, `Tags`) plus `x_`-prefixed AI extension columns (`x_Model`, `x_InputTokens`, `x_OutputTokens`, `x_GpuHours`, `x_UtilizationPct`, `x_IsUntagged`, `x_IsIdleGpu`).
2. **Cross-Cloud Cost-Center Rollup:** Aggregates a team's combined Azure + GCP + Huawei Cloud AI spend against a single monthly budget cap (`OK`, `WARNING`, `CRITICAL`, `BREACH`).
3. **Leave-One-Out 3-Sigma Anomaly Detection:** Evaluates each day's spend against the mean and standard deviation of all other days in the window so a single massive spike does not inflate its own baseline and mask itself.
4. **Waste Surfacing:** Separately quantifies **untagged spend** (missing `cost_center`, `ai_workload`, or `owner_team` in `Tags`) and **idle GPU spend** (`x_GpuHours > 0` with `x_UtilizationPct` below `--idle-threshold`, default `15%`).

## Operating Cadence

- **Daily (Automated CI / Scheduled Job):** Run `focus_ai_normalizer.py` on prior-day billing exports; route anomalies and `CRITICAL`/`BREACH` cost centers to Platform FinOps and team owners.
- **Weekly (30-Min Platform FinOps Review):** Review idle GPU pools, untagged sandbox spend, and token-per-request efficiency regressions.
- **Monthly (Executive Chargeback Close):** Publish the Markdown and JSON chargeback reports to Finance and Engineering leadership; calibrate next month's budgets and commitment vs pay-as-you-go mix.

## Pre-Deployment Inference Capacity Planning

For self-hosted multimodal models, `scripts/inference_capacity_planner.py` estimates monthly cost before deployment and filters candidate clouds by data location, GPU quota, replica limits, and budget. It complements the runtime budget alerts above. See [inference capacity planning](inference-capacity-planning.md).
