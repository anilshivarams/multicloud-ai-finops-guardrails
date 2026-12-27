# Huawei Cloud ModelArts FinOps Guardrail Module
# Pairs Cloud Eye (CES) GPU utilization alarms with Simple Message Notification (SMN)
# to detect both idle dedicated GPU pools and sustained runaway capacity usage.
# Pair with Huawei Cloud BSS monthly budget alerts in the Enterprise Project console.

terraform {
  required_version = ">= 1.6.0"

  required_providers {
    huaweicloud = {
      source  = "huaweicloud/huaweicloud"
      version = "~> 1.70"
    }
  }
}

provider "huaweicloud" {
  region = var.region
}

resource "huaweicloud_smn_topic" "ai_finops_alerts" {
  name         = "modelarts-ai-finops-alerts"
  display_name = "ModelArts AI FinOps Guardrail Alerts"

  tags = {
    cost_center = var.cost_center
    ai_workload = "finops-control-plane"
    owner_team  = "cloud-platform"
    environment = "prod"
  }
}

resource "huaweicloud_ces_alarmrule" "modelarts_idle_gpu" {
  alarm_name           = "modelarts-idle-gpu-waste-alert"
  alarm_action_enabled = true
  alarm_enabled        = true
  alarm_type           = "MULTI_INSTANCE"

  metric {
    namespace = "SYS.ModelArts"
  }

  resources {
    dimensions {
      name  = "instance_id"
      value = var.modelarts_pool_id
    }
  }

  condition {
    period              = 3600
    filter              = "average"
    comparison_operator = "<"
    value               = var.idle_gpu_utilization_threshold
    unit                = "%"
    count               = 3
    suppress_duration   = 3600
    metric_name         = "gpu_util"
    alarm_level         = 3
  }

  alarm_actions {
    type = "notification"
    notification_list = [
      huaweicloud_smn_topic.ai_finops_alerts.topic_urn
    ]
  }
}

resource "huaweicloud_ces_alarmrule" "modelarts_runaway_gpu" {
  alarm_name           = "modelarts-runaway-gpu-spend-alert"
  alarm_action_enabled = true
  alarm_enabled        = true
  alarm_type           = "MULTI_INSTANCE"

  metric {
    namespace = "SYS.ModelArts"
  }

  resources {
    dimensions {
      name  = "instance_id"
      value = var.modelarts_pool_id
    }
  }

  condition {
    period              = 1200
    filter              = "average"
    comparison_operator = ">="
    value               = var.runaway_gpu_utilization_threshold
    unit                = "%"
    count               = 3
    suppress_duration   = 1800
    metric_name         = "gpu_util"
    alarm_level         = 2
  }

  alarm_actions {
    type = "notification"
    notification_list = [
      huaweicloud_smn_topic.ai_finops_alerts.topic_urn
    ]
  }
}
