# AKS cluster
#   * Azure CNI overlay with the Cilium data plane, which also enforces the chart's NetworkPolicy.
#   * Workload identity + OIDC issuer for the application identity (see module "identity").
#   * Azure RBAC for Kubernetes authorization, local accounts disabled: access is Entra ID only.
#   * Key Vault secrets provider add-on with rotation (Secrets Store CSI driver).
#   * Azure Policy add-on, Container Insights and Defender for Containers.
#   * System pool tainted for critical add-ons; the workload runs on an autoscaled user pool.

# User-assigned control plane identity: created up front so that its role assignments exist before
# the cluster does (a system-assigned identity cannot be granted rights on the subnet in advance).
resource "azurerm_user_assigned_identity" "cluster" {
  name                = "id-${var.name}-aks"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_role_assignment" "network" {
  for_each = var.network_contributor_scopes

  scope                            = each.value
  role_definition_name             = "Network Contributor"
  principal_id                     = azurerm_user_assigned_identity.cluster.principal_id
  principal_type                   = "ServicePrincipal"
  skip_service_principal_aad_check = true
}

resource "azurerm_kubernetes_cluster" "this" {
  #checkov:skip=CKV_AZURE_115:A private cluster blocks GitHub-hosted runners; the API server is protected by authorized_ip_ranges, Entra ID and Azure RBAC. Enable private_cluster_enabled together with a self-hosted runner in the VNet.
  #checkov:skip=CKV_AZURE_117:Disk encryption set (customer-managed keys) is out of scope; disks use platform-managed encryption.
  #checkov:skip=CKV_AZURE_226:Ephemeral OS disks depend on the VM size cache; managed OS disks keep every size in the tfvars valid.
  #checkov:skip=CKV_AZURE_227:Encryption at host needs the Microsoft.Compute/EncryptionAtHost feature registered per subscription.

  name                = "aks-${var.name}"
  location            = var.location
  resource_group_name = var.resource_group_name
  dns_prefix          = var.name
  kubernetes_version  = var.kubernetes_version
  sku_tier            = var.sku_tier

  # Nodes live in their own resource group so that Terraform's resource group stays clean.
  node_resource_group = "rg-${var.name}-aks-nodes"

  automatic_upgrade_channel = var.automatic_upgrade_channel
  node_os_upgrade_channel   = var.node_os_upgrade_channel

  private_cluster_enabled           = var.private_cluster_enabled
  local_account_disabled            = true
  role_based_access_control_enabled = true
  oidc_issuer_enabled               = true
  workload_identity_enabled         = true
  azure_policy_enabled              = true
  image_cleaner_enabled             = true
  image_cleaner_interval_hours      = 48

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.cluster.id]
  }

  default_node_pool {
    name                         = "system"
    vm_size                      = var.system_node_size
    node_count                   = var.system_node_count
    auto_scaling_enabled         = false
    vnet_subnet_id               = var.subnet_id
    zones                        = var.zones
    max_pods                     = var.max_pods
    node_public_ip_enabled       = false
    only_critical_addons_enabled = true
    temporary_name_for_rotation  = "systemtmp"

    upgrade_settings {
      max_surge = "33%"
    }
  }

  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_data_plane  = "cilium"
    network_policy      = "cilium"
    pod_cidr            = var.pod_cidr
    service_cidr        = var.service_cidr
    dns_service_ip      = var.dns_service_ip
    load_balancer_sku   = "standard"
    outbound_type       = "loadBalancer"
  }

  azure_active_directory_role_based_access_control {
    azure_rbac_enabled     = true
    tenant_id              = var.tenant_id
    admin_group_object_ids = var.admin_group_object_ids
  }

  # Secrets Store CSI driver + Azure Key Vault provider. The application authenticates with its
  # workload identity; the add-on's own identity is not used.
  key_vault_secrets_provider {
    secret_rotation_enabled  = true
    secret_rotation_interval = "2m"
  }

  # Container Insights.
  oms_agent {
    log_analytics_workspace_id      = var.log_analytics_workspace_id
    msi_auth_for_monitoring_enabled = true
  }

  dynamic "microsoft_defender" {
    for_each = var.defender_enabled ? [1] : []

    content {
      log_analytics_workspace_id = var.log_analytics_workspace_id
    }
  }

  dynamic "api_server_access_profile" {
    for_each = length(var.authorized_ip_ranges) > 0 ? [1] : []

    content {
      authorized_ip_ranges = var.authorized_ip_ranges
    }
  }

  # Keep upgrades inside a predictable window (UTC).
  maintenance_window_auto_upgrade {
    frequency   = "Weekly"
    interval    = 1
    duration    = 4
    day_of_week = "Sunday"
    start_time  = "02:00"
    utc_offset  = "+00:00"
  }

  maintenance_window_node_os {
    frequency   = "Weekly"
    interval    = 1
    duration    = 4
    day_of_week = "Sunday"
    start_time  = "02:00"
    utc_offset  = "+00:00"
  }

  tags = var.tags

  lifecycle {
    ignore_changes = [
      # The auto-upgrade channel moves the patch version; do not fight it.
      kubernetes_version,
    ]
  }

  depends_on = [azurerm_role_assignment.network]
}

resource "azurerm_kubernetes_cluster_node_pool" "user" {
  #checkov:skip=CKV_AZURE_227:Encryption at host needs the Microsoft.Compute/EncryptionAtHost feature registered per subscription.

  name                        = "user"
  kubernetes_cluster_id       = azurerm_kubernetes_cluster.this.id
  mode                        = "User"
  vm_size                     = var.user_node_size
  vnet_subnet_id              = var.subnet_id
  zones                       = var.zones
  max_pods                    = var.max_pods
  node_public_ip_enabled      = false
  auto_scaling_enabled        = true
  min_count                   = var.user_node_min_count
  max_count                   = var.user_node_max_count
  temporary_name_for_rotation = "usertmp"
  tags                        = var.tags

  upgrade_settings {
    max_surge = "33%"
  }

  lifecycle {
    # The cluster autoscaler owns the node count between min and max.
    ignore_changes = [node_count]
  }
}
