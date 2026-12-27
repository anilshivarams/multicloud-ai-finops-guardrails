variable "location" {
  description = "Azure region for the FinOps monitoring resource group."
  type        = string
  default     = "swedencentral"
}

variable "resource_group_name" {
  description = "Resource group hosting the AI FinOps action group."
  type        = string
  default     = "rg-ai-finops-guardrails-prod"
}

variable "budget_name" {
  description = "Name of the subscription-level Azure AI consumption budget."
  type        = string
  default     = "budget-azure-ai-monthly"
}

variable "monthly_budget_usd" {
  description = "Monthly budget cap in USD for tagged Azure AI workloads."
  type        = number
  default     = 25000
}

variable "budget_start_date" {
  description = "Budget start date (first day of month in RFC3339 format)."
  type        = string
  default     = "2026-01-01T00:00:00Z"
}

variable "budget_end_date" {
  description = "Budget end date (RFC3339 format)."
  type        = string
  default     = "2027-01-01T00:00:00Z"
}

variable "cost_center_values" {
  description = "List of cost_center tag values scoped into this AI budget."
  type        = list(string)
  default     = ["cc-1010", "cc-2040", "cc-3080"]
}

variable "alert_emails" {
  description = "Distribution list emails notified on 70%, 90%, and 100% thresholds."
  type        = list(string)
  default     = ["finops-alerts@example.com"]
}
