variable "project_id" {
  description = "GCP project ID hosting the FinOps Pub/Sub notification topic."
  type        = string
}

variable "project_number" {
  description = "Numeric GCP project number scoped into the Vertex AI billing budget."
  type        = string
}

variable "billing_account_id" {
  description = "GCP Cloud Billing account ID (format: 012345-6789AB-CDEF01)."
  type        = string
}

variable "budget_display_name" {
  description = "Display name for the Vertex AI monthly budget."
  type        = string
  default     = "Vertex AI Monthly FinOps Budget"
}

variable "monthly_budget_usd" {
  description = "Monthly budget cap in whole USD units."
  type        = number
  default     = 18000
}

variable "cost_center" {
  description = "Mandatory cost_center label filtered by this budget."
  type        = string
  default     = "cc-2040"
}

variable "vertex_ai_service_id" {
  description = "GCP Cloud Billing service resource ID for Vertex AI (verify in your billing export)."
  type        = string
  default     = "services/C728-1402-75B5"
}
