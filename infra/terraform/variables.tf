# --- Identity of the deployment ----------------------------------------------------------------
variable "environment" {
  description = "Deployment environment. Selects sizing defaults and security posture; must match the Terraform workspace."
  type        = string

  validation {
    condition     = contains(["dev", "test", "prod"], var.environment)
    error_message = "environment must be one of: dev, test, prod."
  }
}

variable "location" {
  description = "Azure region."
  type        = string
  default     = "westeurope"
}

variable "project" {
  description = "Project name, used in resource names and tags."
  type        = string
  default     = "delivery-onboarding-agent"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,28}[a-z0-9]$", var.project))
    error_message = "project must be 4-30 lowercase letters, digits or hyphens, starting with a letter."
  }
}

variable "short_name" {
  description = "Short alphanumeric abbreviation of the project for names with tight length limits (Key Vault: 24 characters, ACR: alphanumeric only)."
  type        = string
  default     = "doa"

  validation {
    condition     = can(regex("^[a-z0-9]{2,6}$", var.short_name))
    error_message = "short_name must be 2-6 lowercase letters or digits."
  }
}

variable "subscription_id" {
  description = "Azure subscription id. Null uses the ARM_SUBSCRIPTION_ID environment variable."
  type        = string
  default     = null
}

variable "cost_center" {
  description = "Value of the cost-center tag."
  type        = string
  default     = "engineering"
}

variable "github_repository" {
  description = "GitHub repository (owner/name) that deploys this environment. Used for tags and for the expected OIDC subject (output github_oidc_subject); the OIDC trust itself is created by scripts/bootstrap_azure_oidc.sh."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", var.github_repository))
    error_message = "github_repository must have the form owner/name."
  }
}

variable "extra_tags" {
  description = "Additional tags merged into the standard tag set."
  type        = map(string)
  default     = {}
}

# --- Network -----------------------------------------------------------------------------------
variable "vnet_address_space" {
  description = "Address space of the virtual network. Use a different /16 per environment. Must not overlap 192.168.0.0/16 (pod overlay) or 172.16.0.0/16 (services)."
  type        = list(string)
  default     = ["10.40.0.0/16"]
}

variable "availability_zones" {
  description = "Availability zones for the node pools and the ingress IP. Use [] for VM sizes or regions without zone support (for example B-series)."
  type        = list(string)
  default     = ["1", "2", "3"]
}

variable "create_ingress_public_ip" {
  description = "Create a static public IP for the ingress-nginx load balancer."
  type        = bool
  default     = true
}

variable "ingress_dns_label" {
  description = "DNS label of the ingress public IP (<label>.<region>.cloudapp.azure.com). Null derives a unique label from project, environment and a hash."
  type        = string
  default     = null
}

# --- AKS ---------------------------------------------------------------------------------------
variable "aks_node_size" {
  description = "VM size of the user node pool that runs the workload."
  type        = string
  default     = "Standard_D2s_v5"
}

variable "aks_node_count" {
  description = "Minimum node count of the user node pool (the cluster autoscaler scales up to aks_max_node_count)."
  type        = number
  default     = 2

  validation {
    condition     = var.aks_node_count >= 1
    error_message = "aks_node_count must be at least 1."
  }
}

variable "aks_max_node_count" {
  description = "Maximum node count of the user node pool."
  type        = number
  default     = 4
}

variable "aks_system_node_size" {
  description = "VM size of the system node pool (at least 2 vCPU and 4 GiB)."
  type        = string
  default     = "Standard_D2s_v5"
}

variable "aks_system_node_count" {
  description = "Node count of the system node pool."
  type        = number
  default     = 1
}

variable "kubernetes_version" {
  description = "Kubernetes version (minor, for example 1.32). Null uses the AKS default; patch upgrades follow the auto-upgrade channel."
  type        = string
  default     = null
}

variable "aks_authorized_ip_ranges" {
  description = "CIDR ranges that may reach the Kubernetes API server (operators and CD runner egress). Empty leaves the API server reachable from the internet, protected by Entra ID, Azure RBAC and disabled local accounts; prod should set it (a check warns), which needs a self-hosted runner or GitHub larger runners with static egress IPs."
  type        = list(string)
  default     = []
}

variable "aks_private_cluster_enabled" {
  description = "Use a private API server endpoint. Requires a CD runner inside the VNet (or peered)."
  type        = bool
  default     = false
}

variable "aks_admin_group_object_ids" {
  description = "Entra group object ids that administer the cluster (Azure RBAC Cluster Admin plus Kubernetes cluster-admin)."
  type        = list(string)
  default     = []
}

variable "aks_defender_enabled" {
  description = "Enable the Microsoft Defender for Containers profile on the cluster (billed per vCore)."
  type        = bool
  default     = true
}

variable "manage_defender_subscription_plan" {
  description = "Also enable the subscription-wide Defender for Containers plan. It is a per-subscription singleton: set to true in exactly one environment/workspace per subscription."
  type        = bool
  default     = false
}

variable "deploy_principal_object_ids" {
  description = "Object ids of the CD identities (printed by scripts/bootstrap_azure_oidc.sh). They receive AcrPush, AKS Cluster User and AKS RBAC Cluster Admin so the pipeline can push images and run helm."
  type        = list(string)
  default     = []
}

# --- Container registry ------------------------------------------------------------------------
variable "create_acr" {
  description = "Create a registry for this environment. Set to false to use a shared registry (see shared_acr_name)."
  type        = bool
  default     = true
}

variable "shared_acr_name" {
  description = "Name of an existing shared registry that receives the AcrPull assignment for this cluster. Used when create_acr is false."
  type        = string
  default     = null

  validation {
    condition     = var.create_acr || var.shared_acr_name != null
    error_message = "shared_acr_name is required when create_acr is false."
  }
}

variable "shared_acr_resource_group_name" {
  description = "Resource group of the shared registry. Used when create_acr is false."
  type        = string
  default     = null

  validation {
    condition     = var.create_acr || var.shared_acr_resource_group_name != null
    error_message = "shared_acr_resource_group_name is required when create_acr is false."
  }
}

variable "acr_allowed_ip_ranges" {
  description = "Premium only (prod): CIDR ranges allowed to reach the registry. Empty keeps it reachable from the internet (authenticated)."
  type        = list(string)
  default     = []
}

# --- Key Vault ---------------------------------------------------------------------------------
variable "keyvault_public_network_access_enabled" {
  description = "Allow the public Key Vault endpoint (behind a deny-by-default firewall). Null = true in dev/test, false in prod. Forbidden in prod."
  type        = bool
  default     = null

  validation {
    condition     = var.environment != "prod" || !coalesce(var.keyvault_public_network_access_enabled, false)
    error_message = "Public network access to Key Vault is not allowed in prod."
  }
}

variable "keyvault_private_endpoint_enabled" {
  description = "Create a private endpoint for Key Vault. Null = true in prod, false elsewhere. Must be true when public access is disabled."
  type        = bool
  default     = null
}

variable "keyvault_allowed_ip_ranges" {
  description = "Public IPs or CIDRs allowed through the Key Vault firewall in dev/test (your workstation, runner egress). When set, the firewall denies everything else, including hosted CI runners; when empty the dev/test firewall allows any authenticated caller with a role."
  type        = list(string)
  default     = []
}

variable "keyvault_secrets_officer_object_ids" {
  description = "Object ids of the people or groups that seed and rotate the secrets (Key Vault Secrets Officer), for example your own user. Needed to run az keyvault secret set."
  type        = list(string)
  default     = []
}

variable "create_keyvault_secret_placeholders" {
  description = "Create the anthropic-api-key and github-token secrets as placeholders. Requires data plane access to the vault from where Terraform runs; set to false in prod when applying from a hosted runner and create the secrets from inside the VNet."
  type        = bool
  default     = true
}

variable "secret_expiration_date" {
  description = "Expiration date (RFC 3339) set on the Key Vault secrets."
  type        = string
  default     = "2030-12-31T23:59:59Z"
}

# --- Observability -----------------------------------------------------------------------------
variable "log_retention_days" {
  description = "Log Analytics retention in days. Null = 30 in dev/test, 90 in prod."
  type        = number
  default     = null
}

variable "log_daily_quota_gb" {
  description = "Daily Log Analytics ingestion cap in GB (-1 = unlimited)."
  type        = number
  default     = -1
}
