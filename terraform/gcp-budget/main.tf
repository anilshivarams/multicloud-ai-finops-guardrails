terraform {
  required_version = ">= 1.6.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project               = var.project_id
  billing_project       = var.project_id
  user_project_override = true
}

resource "google_pubsub_topic" "ai_finops_alerts" {
  name    = "vertex-ai-finops-budget-alerts"
  project = var.project_id

  labels = {
    cost_center = var.cost_center
    ai_workload = "finops-control-plane"
    owner_team  = "cloud-platform"
    environment = "prod"
  }
}

resource "google_billing_budget" "vertex_ai_monthly" {
  billing_account = var.billing_account_id
  display_name    = var.budget_display_name

  budget_filter {
    projects = ["projects/${var.project_number}"]
    services = [var.vertex_ai_service_id]
    labels = {
      cost_center = var.cost_center
    }
  }

  amount {
    specified_amount {
      currency_code = "USD"
      units         = tostring(var.monthly_budget_usd)
    }
  }

  threshold_rules {
    threshold_percent = 0.7
    spend_basis       = "CURRENT_SPEND"
  }

  threshold_rules {
    threshold_percent = 0.9
    spend_basis       = "CURRENT_SPEND"
  }

  threshold_rules {
    threshold_percent = 1.0
    spend_basis       = "FORECASTED_SPEND"
  }

  all_updates_rule {
    pubsub_topic   = google_pubsub_topic.ai_finops_alerts.id
    schema_version = "1.0"
  }
}
