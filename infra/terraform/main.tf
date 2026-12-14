resource "azurerm_resource_group" "this" {
  name     = "rg-${local.base_name}"
  location = var.location
  tags     = local.tags

  lifecycle {
    # Guards against applying one environment's tfvars to another environment's state.
    precondition {
      condition     = terraform.workspace == var.environment
      error_message = "Terraform workspace \"${terraform.workspace}\" does not match environment \"${var.environment}\". Run: terraform workspace select -or-create ${var.environment}"
    }

    # With neither a public endpoint nor a private endpoint nothing could read the secrets.
    precondition {
      condition     = local.kv_public_access || local.kv_private_endpoint
      error_message = "Key Vault needs either public access (behind the firewall) or a private endpoint; with both disabled nothing can read the secrets."
    }
  }
}

module "network" {
  source = "./modules/network"

  name                          = local.base_name
  location                      = var.location
  resource_group_name           = azurerm_resource_group.this.name
  vnet_address_space            = var.vnet_address_space
  aks_subnet_cidr               = local.aks_subnet_cidr
  private_endpoints_subnet_cidr = local.pe_subnet_cidr
  create_ingress_public_ip      = var.create_ingress_public_ip
  ingress_dns_label             = var.create_ingress_public_ip ? local.ingress_label : null
  zones                         = var.availability_zones
  tags                          = local.tags
}

module "observability" {
  source = "./modules/observability"

  name                = local.base_name
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  retention_in_days   = local.log_retention_days
  daily_quota_gb      = var.log_daily_quota_gb
  tags                = local.tags

  # Keys are static so that for_each can be planned before the resources exist.
  diagnostic_targets = {
    for key, target in {
      aks = {
        id = module.aks.id
        log_categories = [
          "kube-apiserver",
          "kube-audit-admin", # admin-only audit events; "kube-audit" is far more verbose and costly
          "kube-controller-manager",
          "kube-scheduler",
          "cluster-autoscaler",
          "guard",
        ]
      }
      keyvault = {
        id             = module.keyvault.id
        log_categories = ["AuditEvent", "AzurePolicyEvaluationDetails"]
      }
      acr = {
        id             = coalesce(one(module.acr[*].id), "unused")
        log_categories = ["ContainerRegistryRepositoryEvents", "ContainerRegistryLoginEvents"]
      }
    } : key => target if key != "acr" || var.create_acr
  }
}

module "aks" {
  source = "./modules/aks"

  name                       = local.base_name
  location                   = var.location
  resource_group_name        = azurerm_resource_group.this.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  subnet_id                  = module.network.aks_subnet_id
  log_analytics_workspace_id = module.observability.log_analytics_workspace_id
  kubernetes_version         = var.kubernetes_version
  sku_tier                   = local.aks_sku_tier
  system_node_size           = var.aks_system_node_size
  system_node_count          = var.aks_system_node_count
  user_node_size             = var.aks_node_size
  user_node_min_count        = var.aks_node_count
  user_node_max_count        = max(var.aks_max_node_count, var.aks_node_count)
  zones                      = var.availability_zones
  authorized_ip_ranges       = var.aks_authorized_ip_ranges
  private_cluster_enabled    = var.aks_private_cluster_enabled
  admin_group_object_ids     = var.aks_admin_group_object_ids
  defender_enabled           = var.aks_defender_enabled
  tags                       = local.tags

  # The cluster identity manages the load balancer, so it needs rights on the node subnet and on
  # the pre-created ingress IP (which lives in this resource group, not in the node group).
  network_contributor_scopes = merge(
    { aks_subnet = module.network.aks_subnet_id },
    var.create_ingress_public_ip ? { ingress_ip = module.network.ingress_public_ip_id } : {},
  )
}

module "acr" {
  source = "./modules/acr"
  count  = var.create_acr ? 1 : 0

  name                  = local.acr_name
  location              = var.location
  resource_group_name   = azurerm_resource_group.this.name
  sku                   = local.acr_sku
  aks_kubelet_object_id = module.aks.kubelet_identity_object_id
  allowed_ip_ranges     = var.acr_allowed_ip_ranges
  tags                  = local.tags
}

# Shared registry mode: the registry exists elsewhere; only grant this cluster pull access.
data "azurerm_container_registry" "shared" {
  count = var.create_acr ? 0 : 1

  name                = var.shared_acr_name
  resource_group_name = var.shared_acr_resource_group_name
}

resource "azurerm_role_assignment" "shared_acr_pull" {
  count = var.create_acr ? 0 : 1

  scope                            = data.azurerm_container_registry.shared[0].id
  role_definition_name             = "AcrPull"
  principal_id                     = module.aks.kubelet_identity_object_id
  principal_type                   = "ServicePrincipal"
  skip_service_principal_aad_check = true
}

module "keyvault" {
  source = "./modules/keyvault"

  name                                         = local.key_vault_name
  location                                     = var.location
  resource_group_name                          = azurerm_resource_group.this.name
  tenant_id                                    = data.azurerm_client_config.current.tenant_id
  soft_delete_retention_days                   = local.kv_soft_delete_days
  public_network_access_enabled                = local.kv_public_access
  allowed_ip_ranges                            = var.keyvault_allowed_ip_ranges
  firewall_default_action                      = local.kv_default_action
  secrets_officer_principal_ids                = var.keyvault_secrets_officer_object_ids
  allowed_subnet_ids                           = [module.network.aks_subnet_id]
  private_endpoint_enabled                     = local.kv_private_endpoint
  private_endpoint_subnet_id                   = module.network.private_endpoints_subnet_id
  vnet_id                                      = module.network.vnet_id
  create_secret_placeholders                   = var.create_keyvault_secret_placeholders
  secret_expiration_date                       = var.secret_expiration_date
  application_insights_connection_string       = module.observability.application_insights_connection_string
  store_application_insights_connection_string = var.create_keyvault_secret_placeholders
  tags                                         = local.tags
}

module "identity" {
  source = "./modules/identity"

  name                 = local.base_name
  location             = var.location
  resource_group_name  = azurerm_resource_group.this.name
  oidc_issuer_url      = module.aks.oidc_issuer_url
  key_vault_id         = module.keyvault.id
  namespace            = local.app_namespace
  service_account_name = local.app_service_account_name
  tags                 = local.tags
}

# Non-blocking reminder: hosted CI runners have no stable egress IP, so a restricted API server
# needs a runner with a fixed address. Prod should still do it (see docs/DEPLOYMENT.md).
check "prod_api_server_is_restricted" {
  assert {
    condition     = !local.is_prod || length(var.aks_authorized_ip_ranges) > 0 || var.aks_private_cluster_enabled
    error_message = "Prod: the Kubernetes API server is reachable from the internet. Set aks_authorized_ip_ranges to the egress ranges of the CD runner and operators, or enable aks_private_cluster_enabled."
  }
}

# Subscription-wide Defender for Containers plan (singleton per subscription, opt-in).
resource "azurerm_security_center_subscription_pricing" "containers" {
  count = var.manage_defender_subscription_plan ? 1 : 0

  tier          = "Standard"
  resource_type = "Containers"
}
