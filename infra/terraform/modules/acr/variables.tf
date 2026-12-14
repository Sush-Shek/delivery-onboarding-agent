variable "name" {
  description = "Registry name: 5-50 lowercase alphanumeric characters, globally unique."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group of the registry."
  type        = string
}

variable "sku" {
  description = "Registry SKU. Premium in prod (zone redundancy, retention, trust policy, network rules), Standard elsewhere."
  type        = string

  validation {
    condition     = contains(["Standard", "Premium"], var.sku)
    error_message = "sku must be Standard or Premium."
  }
}

variable "aks_kubelet_object_id" {
  description = "Object id of the AKS kubelet identity that receives the AcrPull role."
  type        = string
}

variable "allowed_ip_ranges" {
  description = "Premium only: CIDR ranges allowed to reach the registry. Empty keeps the registry reachable from the internet (authenticated), which GitHub-hosted runners need to push."
  type        = list(string)
  default     = []
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}
