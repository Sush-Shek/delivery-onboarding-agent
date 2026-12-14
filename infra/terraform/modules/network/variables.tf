variable "name" {
  description = "Base name used to derive resource names (for example delivery-onboarding-agent-dev)."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group that holds the network resources."
  type        = string
}

variable "vnet_address_space" {
  description = "Address space of the virtual network. The AKS and private endpoint subnets are carved out of the first range."
  type        = list(string)
}

variable "aks_subnet_cidr" {
  description = "CIDR of the AKS node subnet. With Azure CNI overlay only nodes consume addresses from it."
  type        = string
}

variable "private_endpoints_subnet_cidr" {
  description = "CIDR of the subnet that hosts private endpoints (Key Vault)."
  type        = string
}

variable "create_ingress_public_ip" {
  description = "Create a static Standard public IP for the ingress-nginx load balancer."
  type        = bool
  default     = true
}

variable "ingress_dns_label" {
  description = "Optional DNS label for the ingress public IP (<label>.<region>.cloudapp.azure.com). Must be unique per region. Null disables it."
  type        = string
  default     = null
}

variable "zones" {
  description = "Availability zones for the public IP. Empty for regions or sizes without zone support."
  type        = list(string)
  default     = []
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}
