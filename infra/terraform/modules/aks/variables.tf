variable "name" {
  description = "Base name used to derive resource names (for example delivery-onboarding-agent-dev)."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group of the cluster."
  type        = string
}

variable "tenant_id" {
  description = "Microsoft Entra tenant id used for Azure RBAC on the cluster."
  type        = string
}

variable "subnet_id" {
  description = "Subnet for the node pools."
  type        = string
}

variable "log_analytics_workspace_id" {
  description = "Log Analytics workspace for Container Insights and Defender."
  type        = string
}

variable "kubernetes_version" {
  description = "Kubernetes minor (for example 1.32) or patch version. Null uses the AKS default; patch upgrades follow automatic_upgrade_channel."
  type        = string
  default     = null
}

variable "sku_tier" {
  description = "AKS control plane tier: Free, Standard (financially backed SLA) or Premium."
  type        = string
  default     = "Free"

  validation {
    condition     = contains(["Free", "Standard", "Premium"], var.sku_tier)
    error_message = "sku_tier must be Free, Standard or Premium."
  }
}

variable "automatic_upgrade_channel" {
  description = "Cluster auto-upgrade channel: none, patch, stable, rapid or node-image."
  type        = string
  default     = "patch"
}

variable "node_os_upgrade_channel" {
  description = "Node OS upgrade channel: None, Unmanaged, SecurityPatch or NodeImage."
  type        = string
  default     = "NodeImage"
}

variable "system_node_size" {
  description = "VM size of the system node pool."
  type        = string
}

variable "system_node_count" {
  description = "Node count of the system pool (fixed; the pool only runs cluster add-ons)."
  type        = number
}

variable "user_node_size" {
  description = "VM size of the user node pool that runs the workload."
  type        = string
}

variable "user_node_min_count" {
  description = "Minimum node count of the user pool (cluster autoscaler)."
  type        = number
}

variable "user_node_max_count" {
  description = "Maximum node count of the user pool (cluster autoscaler)."
  type        = number
}

variable "zones" {
  description = "Availability zones for the node pools. Empty for regions or VM sizes without zone support."
  type        = list(string)
  default     = []
}

variable "max_pods" {
  description = "Maximum pods per node."
  type        = number
  default     = 110
}

variable "pod_cidr" {
  description = "Overlay pod CIDR (not routable in the VNet). Must not overlap the VNet or service CIDR."
  type        = string
  default     = "192.168.0.0/16"
}

variable "service_cidr" {
  description = "Kubernetes service CIDR. Must not overlap the VNet or pod CIDR."
  type        = string
  default     = "172.16.0.0/16"
}

variable "dns_service_ip" {
  description = "Cluster DNS service IP, inside service_cidr."
  type        = string
  default     = "172.16.0.10"
}

variable "authorized_ip_ranges" {
  description = "CIDR ranges allowed to reach the Kubernetes API server. Empty means unrestricted (dev only)."
  type        = list(string)
  default     = []
}

variable "private_cluster_enabled" {
  description = "Use a private API server endpoint. Requires runners with network access to the VNet."
  type        = bool
  default     = false
}

variable "admin_group_object_ids" {
  description = "Entra group object ids granted cluster-admin through Kubernetes RBAC."
  type        = list(string)
  default     = []
}

variable "defender_enabled" {
  description = "Enable the Microsoft Defender for Containers profile on the cluster."
  type        = bool
  default     = true
}

variable "network_contributor_scopes" {
  description = "Map of label => resource id on which the cluster identity gets Network Contributor (node subnet, ingress public IP). Keys must be known at plan time."
  type        = map(string)
  default     = {}
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default     = {}
}
