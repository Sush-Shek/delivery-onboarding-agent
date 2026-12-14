data "azurerm_client_config" "current" {}

locals {
  is_prod = var.environment == "prod"

  # Base name, for example delivery-onboarding-agent-dev.
  base_name = "${var.project}-${var.environment}"

  # Deterministic 5-character suffix for globally unique names (Key Vault, ACR, DNS label). It
  # is stable for a given subscription/project/environment, so no random provider is needed.
  suffix = substr(sha256("${data.azurerm_client_config.current.subscription_id}/${var.project}/${var.environment}"), 0, 5)

  key_vault_name = "kv-${var.short_name}-${var.environment}-${local.suffix}"
  acr_name       = "acr${var.short_name}${var.environment}${local.suffix}"
  ingress_label  = var.ingress_dns_label != null ? var.ingress_dns_label : "${local.base_name}-${local.suffix}"

  # Network: /24 for nodes, /24 for private endpoints, both carved out of the first range.
  aks_subnet_cidr = cidrsubnet(var.vnet_address_space[0], 8, 0)
  pe_subnet_cidr  = cidrsubnet(var.vnet_address_space[0], 8, 1)

  # Environment dependent defaults (explicit variables win).
  aks_sku_tier        = local.is_prod ? "Standard" : "Free"
  acr_sku             = local.is_prod ? "Premium" : "Standard"
  kv_public_access    = var.keyvault_public_network_access_enabled != null ? var.keyvault_public_network_access_enabled : !local.is_prod
  kv_private_endpoint = var.keyvault_private_endpoint_enabled != null ? var.keyvault_private_endpoint_enabled : local.is_prod
  kv_soft_delete_days = local.is_prod ? 90 : 7
  # dev/test: open to authenticated callers unless an IP allow-list is given (CI runners have no stable IP).
  kv_default_action    = local.kv_public_access && length(var.keyvault_allowed_ip_ranges) == 0 ? "Allow" : "Deny"
  log_retention_days   = var.log_retention_days != null ? var.log_retention_days : (local.is_prod ? 90 : 30)
  deploy_principal_ids = toset(var.deploy_principal_object_ids)

  tags = merge(
    {
      environment = var.environment
      project     = var.project
      managed-by  = "terraform"
      cost-center = var.cost_center
      source-repo = var.github_repository
    },
    var.extra_tags,
  )

  # Namespace and service account that the federated credential trusts. The Helm chart pins the
  # same values (namespaceOverride, serviceAccount.name).
  app_namespace            = "onboarding"
  app_service_account_name = "delivery-onboarding-agent"
}
