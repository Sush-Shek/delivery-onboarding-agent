variable "name" {
  description = "Key Vault name: 3-24 characters, alphanumeric and hyphens, globally unique."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group of the vault."
  type        = string
}

variable "tenant_id" {
  description = "Microsoft Entra tenant id."
  type        = string
}

variable "soft_delete_retention_days" {
  description = "Soft delete retention (7-90 days)."
  type        = number
  default     = 90
}

variable "public_network_access_enabled" {
  description = "Allow access over the public endpoint (still filtered by the firewall). Must be false in prod."
  type        = bool
}

variable "allowed_ip_ranges" {
  description = "Public IPv4 addresses or CIDR ranges allowed through the vault firewall (operators, self-hosted runners). Single hosts must be plain addresses, not /32. Only used when public access is enabled."
  type        = list(string)
  default     = []
}

variable "firewall_default_action" {
  description = "Default action of the vault firewall for public traffic: Allow or Deny. Deny is always used when public access is disabled."
  type        = string
  default     = "Deny"

  validation {
    condition     = contains(["Allow", "Deny"], var.firewall_default_action)
    error_message = "firewall_default_action must be Allow or Deny."
  }
}

variable "secrets_officer_principal_ids" {
  description = "Object ids of people or groups that may create and update secrets (Key Vault Secrets Officer), for example to run az keyvault secret set."
  type        = list(string)
  default     = []
}

variable "allowed_subnet_ids" {
  description = "Subnets (with the Microsoft.KeyVault service endpoint) allowed through the vault firewall. Only used when public access is enabled."
  type        = list(string)
  default     = []
}

variable "private_endpoint_enabled" {
  description = "Create a private endpoint and the privatelink DNS zone."
  type        = bool
  default     = false
}

variable "private_endpoint_subnet_id" {
  description = "Subnet for the private endpoint. Required when private_endpoint_enabled is true."
  type        = string
  default     = null
}

variable "vnet_id" {
  description = "Virtual network linked to the privatelink DNS zone. Required when private_endpoint_enabled is true."
  type        = string
  default     = null
}

variable "create_secret_placeholders" {
  description = "Create the anthropic-api-key and github-token secrets with a placeholder value. Needs network access to the vault data plane, so it is not possible from a hosted runner when public access is disabled."
  type        = bool
  default     = true
}

variable "secret_expiration_date" {
  description = "Expiration (RFC 3339) set on the secrets so that stale credentials are visible. Rotate before this date; Terraform does not reset it."
  type        = string
  default     = "2030-12-31T23:59:59Z"
}

variable "application_insights_connection_string" {
  description = "Connection string stored as the appinsights-connection-string secret, read by the OpenTelemetry Collector sidecar."
  type        = string
  sensitive   = true
}

variable "store_application_insights_connection_string" {
  description = "Store the connection string in the vault. Must be a plan-time constant."
  type        = bool
  default     = true
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}
