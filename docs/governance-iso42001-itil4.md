# ISO/IEC 42001:2023 & ITIL 4 Control Mapping

AI FinOps guardrails are not only cost controls; they are auditable operational and responsible-use controls. Unbounded token consumption, unapproved GPU provisioning, and untagged shadow AI deployments create both financial exposure and compliance findings.

This matrix maps every technical artifact in this repository to exact **ISO/IEC 42001:2023** Annex A controls and **ITIL 4** management practices.

## 1. Control Traceability Matrix

| Repository Artifact | Technical Guardrail | ISO/IEC 42001:2023 Annex A Control | ITIL 4 Practice |
|---|---|---|---|
| `policies/azure/require-ai-cost-allocation-tags.json` | Enforces mandatory `cost_center`, `ai_workload`, `owner_team`, `environment` tags on Azure AI & AKS | **A.6.2.5** (AI system deployment), **A.9.2** (Processes for responsible use of AI systems), **A.9.3** (Objectives for responsible use of AI system) | Service Financial Management, Service Configuration Management |
| `policies/gcp/org-policy-vertex-region-and-labels.yaml` + `policies/gcp/vertex-label-contract.yaml` | Native `gcloud` Org Policy restricting Vertex AI residency regions via Resource Manager tags, plus FinOps label and API contract | **A.6.2.5** (AI system deployment), **A.9.2** (Processes for responsible use of AI systems), **A.9.3** (Objectives for responsible use of AI system) | Service Financial Management, Information Security Management |
| `policies/huawei/modelarts-quota-and-tag-policy.json` | Denies untagged ModelArts jobs and blocks unapproved high-cost GPU flavors in non-prod | **A.6.2.5** (AI system deployment), **A.9.2** (Processes for responsible use of AI systems), **A.10.3** (Suppliers) | Service Financial Management, Capacity and Performance Management |
| `terraform/azure-budget/`, `terraform/gcp-budget/`, `terraform/huawei-budget/` | Automated 70%/90%/100% budget alerts and idle/runaway GPU alarms via IaC | **A.6.2.8** (AI system recording of event logs), **A.9.3** (Objectives for responsible use of AI system) | Service Financial Management, Monitoring and Event Management |
| `scripts/focus_ai_normalizer.py` | Multi-cloud FOCUS 1.2 normalization, cost-center chargeback, leave-one-out 3-sigma anomaly detection, untagged & idle GPU reporting | **A.6.2.8** (AI system recording of event logs), **A.9.2** (Processes for responsible use of AI systems), **A.10.3** (Suppliers) | Service Financial Management, Capacity and Performance Management |
| `scripts/validate_repo.py` + `.github/workflows/ci.yml` | Automated CI verification of policies, Terraform guardrails, unit tests, and hygiene gates | **A.6.2.5** (AI system deployment), **A.10.3** (Suppliers) | Change Enablement |

## 2. ITIL 4 Service Financial Management & Capacity Governance

| Governance Event | Trigger | Automated Action | Human Approval / Escalation |
|---|---|---|---|
| **70% Budget Warning** | Actual monthly spend >= 70% | Email / Pub/Sub / SMN notification to `owner_team` | Team lead reviews token/GPU trend in weekly FinOps sync |
| **90% Budget Critical** | Actual monthly spend >= 90% | High-priority alert to `owner_team` and Platform FinOps | Mandatory review of non-prod workloads and prompt/retry loops |
| **100% Forecasted / Actual Breach** | Forecasted or actual spend >= 100% | CI gate (`--fail-on-breach`) flags breach; emergency review opened | Normal Change required to raise budget cap; otherwise non-prod quota throttled |
| **3-Sigma Daily Anomaly** | Leave-one-out daily spend >= 3.0 sigma | Highlighted in daily executive chargeback report | Incident triage within 4 business hours to rule out runaway agent loops |
| **Idle GPU Pool (<15% Util)** | Sustained low GPU utilization over 3+ hours | Huawei CES alarm + FOCUS 1.2 idle GPU report line item | Reclaim or schedule auto-stop within 5 business days |

## 3. Audit Evidence Trail

Running `focus_ai_normalizer.py --json-out` on a daily schedule produces an immutable, timestamped JSON ledger of multi-cloud AI usage, supplier spend distribution (`A.10.3`), anomalous events (`A.6.2.8`), and policy compliance (`A.6.2.5`, `A.9.2`, `A.9.3`) suitable for internal audit and ISO/IEC 42001 surveillance reviews.
