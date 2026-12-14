variable "name" {
  description = "Base name used to derive resource names (for example delivery-onboarding-agent-dev)."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group of the workspace."
  type        = string
}

variable "retention_in_days" {
  description = "Log Analytics retention (30-730 days)."
  type        = number
  default     = 30
}

variable "daily_quota_gb" {
  description = "Daily ingestion cap in GB (-1 = unlimited). A cap protects dev and test from runaway log costs."
  type        = number
  default     = -1
}

variable "diagnostic_targets" {
  description = "Resources whose logs and metrics are sent to the workspace: key => { id, log_categories }. Keys must be known at plan time."
  type = map(object({
    id             = string
    log_categories = list(string)
  }))
  default = {}
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}
