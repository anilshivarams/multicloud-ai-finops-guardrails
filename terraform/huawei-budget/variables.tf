variable "region" {
  description = "Huawei Cloud region for ModelArts monitoring and SMN alerting."
  type        = string
  default     = "me-east-1"
}

variable "modelarts_pool_id" {
  description = "Dedicated ModelArts resource pool ID monitored for runaway or idle GPU spend."
  type        = string
}

variable "cost_center" {
  description = "Mandatory FinOps cost_center tag applied to the SMN alert topic."
  type        = string
  default     = "cc-3080"
}

variable "idle_gpu_utilization_threshold" {
  description = "Average GPU utilization percentage below which a dedicated pool is flagged as idle waste."
  type        = number
  default     = 15
}

variable "runaway_gpu_utilization_threshold" {
  description = "Sustained GPU utilization percentage triggering capacity and spend review."
  type        = number
  default     = 90
}
