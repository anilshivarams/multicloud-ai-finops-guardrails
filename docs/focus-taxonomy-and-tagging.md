# Unified Tagging Contract & FinOps FOCUS 1.2 Alignment

Accurate multi-cloud AI chargeback fails when Azure uses `CostCenter`, GCP uses `cost-center`, and Huawei Cloud uses `cc`. This repository enforces one strict, lowercase, underscore-delimited tagging contract across all three clouds and maps it to the **FinOps Open Cost and Usage Specification (FOCUS 1.2)** with `x_`-prefixed AI telemetry extension columns.

## 1. Mandatory Cross-Cloud Tag / Label Contract

| Key | Required Format | Example | Purpose |
|---|---|---|---|
| `cost_center` | `^cc-[0-9]{4}$` | `cc-1010` | Finance general-ledger chargeback target |
| `ai_workload` | `^[a-z0-9-]{3,40}$` | `customer-support-rag` | Logical AI product, agent, or pipeline |
| `owner_team` | `^[a-z0-9-]{3,40}$` | `cx-platform` | Accountable engineering team for alerts & optimization |
| `environment` | `prod`, `staging`, `nonprod`, `sandbox` | `prod` | Separates production SLO spend from experimentation |

Note: Underscores (`_`) are chosen intentionally because GCP labels only allow lowercase letters, digits, underscores, and hyphens, and both Azure Tags and Huawei Cloud TMS tags accept lowercase underscores cleanly.

## 2. Provider Export to FOCUS 1.2 Schema Mapping

| FOCUS 1.2 Column | Type | Azure Cost / AI Telemetry | GCP BigQuery Billing Export | Huawei Cloud BSS / ModelArts |
|---|---|---|---|---|
| `ChargePeriodStart` | Standard | `date` | `usage_date` | `bill_date` |
| `ProviderName` | Standard | Constant `Azure` | Constant `GCP` | Constant `HuaweiCloud` |
| `ServiceName` | Standard | `service` (`Azure OpenAI`, `Azure AI Foundry`) | `service_name` (`Vertex AI`) | `cloud_service` (`ModelArts`) |
| `BillingCurrency` | Standard | Constant `USD` | Constant `USD` | Constant `USD` |
| `EffectiveCost` | Standard | `effective_cost_usd` (amortized net cost) | `cost_usd` (net after discounts) | `effective_amount_usd` (amortized net cost) |
| `Tags` | Standard (JSON object) | `cost_center`, `ai_workload`, `owner_team`, `environment` | `label_cost_center`, `label_ai_workload`, `label_owner_team`, `label_environment` | `tag_cost_center`, `tag_ai_workload`, `tag_owner_team`, `tag_environment` |
| `x_Model` | Extension | `model` (`gpt-4o`, `gpt-4o-mini`) | `model_name` (`gemini-2.5-pro`) | `model_flavor` (`pangu-cv-v3`, GPU flavor) |
| `x_InputTokens` | Extension | `input_tokens` | `prompt_tokens` | `input_tokens` |
| `x_OutputTokens` | Extension | `output_tokens` | `completion_tokens` | `output_tokens` |
| `x_GpuHours` | Extension | `gpu_hours` | `accelerator_hours` | `gpu_hours` |
| `x_UtilizationPct` | Extension | `utilization_pct` | `avg_utilization_pct` | `gpu_util_pct` |
| `x_IsUntagged` | Extension | Derived flag (missing mandatory `Tags` key) | Derived flag (missing mandatory `Tags` key) | Derived flag (missing mandatory `Tags` key) |
| `x_IsIdleGpu` | Extension | Derived flag (`x_GpuHours > 0` & low util) | Derived flag (`x_GpuHours > 0` & low util) | Derived flag (`x_GpuHours > 0` & low util) |

## 3. Handling Non-Compliant Records, FX Normalization & Sample Pricing

- **Untagged Spend:** Any record missing `cost_center`, `ai_workload`, or `owner_team` (or containing `none`, `null`, `n/a`, `unknown`) is normalized to `untagged` inside `Tags` and isolated in the executive report rather than silently dropped. Untagged spend is assigned to the sponsoring engineering leader's default overhead pool until remediated.
- **Idle GPU Waste:** Dedicated GPU pools or notebook instances with `x_GpuHours > 0` and `x_UtilizationPct` below `15%` (configurable via `--idle-threshold`) are flagged via `x_IsIdleGpu` for right-sizing, auto-stop scheduling, or migration from dedicated capacity to pay-as-you-go endpoints.
- **Effective Cost Principle:** All reports use net amortized `EffectiveCost` (reflecting reserved capacity, committed-use discounts, and enterprise agreements) rather than list price so Finance chargeback reconciles cleanly with invoices.
- **Upstream USD FX Normalization:** This normalizer expects billing exports that have already been normalized upstream to USD (for example, via Finance monthly FX tables in the billing ELT pipeline when accounts bill in EUR, AED, or CNY), emitting `BillingCurrency: "USD"` uniformly across providers.
- **Illustrative Synthetic CSV Pricing:** All token volumes, GPU hours, and dollar figures in `examples/*.csv` are illustrative synthetic demonstration data created for testing and validation, not live Azure, GCP, or Huawei Cloud price sheets.
