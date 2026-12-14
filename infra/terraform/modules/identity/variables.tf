variable "name" {
  description = "Base name used to derive resource names (for example delivery-onboarding-agent-dev)."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group of the identity."
  type        = string
}

variable "oidc_issuer_url" {
  description = "OIDC issuer URL of the AKS cluster."
  type        = string
}

variable "key_vault_id" {
  description = "Key Vault on which the identity gets the Key Vault Secrets User role."
  type        = string
}

variable "namespace" {
  description = "Kubernetes namespace of the service account. Must match namespaceOverride in the Helm chart."
  type        = string
  default     = "onboarding"
}

variable "service_account_name" {
  description = "Kubernetes service account name. Must match serviceAccount.name in the Helm chart."
  type        = string
  default     = "delivery-onboarding-agent"
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}
