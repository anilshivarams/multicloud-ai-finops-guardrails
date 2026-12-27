terraform {
  required_version = ">= 1.6.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }
}

# azurerm ~> 4.0 requires ARM_SUBSCRIPTION_ID in the environment (or an explicit subscription_id argument).
provider "azurerm" {
  features {}
}

data "azurerm_subscription" "current" {}

resource "azurerm_resource_group" "ai_finops" {
  name     = var.resource_group_name
  location = var.location

  tags = {
    cost_center = "cc-1010"
    ai_workload = "finops-control-plane"
    owner_team  = "cloud-platform"
    environment = "prod"
  }
}

resource "azurerm_monitor_action_group" "ai_finops" {
  name                = "ag-ai-finops-alerts"
  resource_group_name = azurerm_resource_group.ai_finops.name
  short_name          = "aifinops"

  dynamic "email_receiver" {
    for_each = toset(var.alert_emails)
    content {
      name                    = "finops-${replace(email_receiver.value, "@", "-")}"
      email_address           = email_receiver.value
      use_common_alert_schema = true
    }
  }
}

resource "azurerm_consumption_budget_subscription" "ai_monthly" {
  name            = var.budget_name
  subscription_id = data.azurerm_subscription.current.id

  amount     = var.monthly_budget_usd
  time_grain = "Monthly"

  time_period {
    start_date = var.budget_start_date
    end_date   = var.budget_end_date
  }

  filter {
    tag {
      name   = "cost_center"
      values = var.cost_center_values
    }
  }

  notification {
    enabled        = true
    threshold      = 70.0
    operator       = "GreaterThanOrEqualTo"
    threshold_type = "Actual"
    contact_emails = var.alert_emails
    contact_groups = [azurerm_monitor_action_group.ai_finops.id]
  }

  notification {
    enabled        = true
    threshold      = 90.0
    operator       = "GreaterThanOrEqualTo"
    threshold_type = "Actual"
    contact_emails = var.alert_emails
    contact_groups = [azurerm_monitor_action_group.ai_finops.id]
  }

  notification {
    enabled        = true
    threshold      = 100.0
    operator       = "GreaterThanOrEqualTo"
    threshold_type = "Forecasted"
    contact_emails = var.alert_emails
    contact_groups = [azurerm_monitor_action_group.ai_finops.id]
  }
}
