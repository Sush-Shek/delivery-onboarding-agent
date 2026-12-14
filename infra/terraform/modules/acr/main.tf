# Azure Container Registry
#   * Admin user disabled and anonymous pull disabled: access is Entra ID only
#     (AcrPush for the CD identity, AcrPull for the AKS kubelet identity).
#   * Premium (prod): zone redundancy, untagged manifest retention, trust policy, optional IP rules.

locals {
  premium = var.sku == "Premium"
}

resource "azurerm_container_registry" "this" {
  #checkov:skip=CKV_AZURE_139:GitHub-hosted runners push images over the public endpoint (authenticated with Entra ID). Set allowed_ip_ranges on Premium, or use a self-hosted runner, to restrict it.
  #checkov:skip=CKV_AZURE_165:Geo-replication doubles the registry cost; enable it per environment when a multi-region failover is required.
  #checkov:skip=CKV_AZURE_166:Image quarantine is a preview feature that is not enabled.
  #checkov:skip=CKV_AZURE_237:Dedicated data endpoints are not required while the registry is reachable through its login server.
  #checkov:skip=CKV_AZURE_163:Image vulnerability scanning is done in CI (Trivy on the built image) and by the subscription-level Defender for Containers plan, not per registry.
  #checkov:skip=CKV_AZURE_233:Zone redundancy is enabled on Premium (prod) through zone_redundancy_enabled; the Standard SKU used in dev and test does not offer it.
  #checkov:skip=CKV_AZURE_164:The trust policy is enabled on Premium (prod) through trust_policy_enabled; it is not available on Standard.

  name                = var.name
  location            = var.location
  resource_group_name = var.resource_group_name
  sku                 = var.sku

  admin_enabled                 = false
  anonymous_pull_enabled        = false
  public_network_access_enabled = true
  network_rule_bypass_option    = "AzureServices"
  zone_redundancy_enabled       = local.premium ? true : null

  # Premium only. Content trust note: Docker Content Trust (trust_policy_enabled) is the built-in
  # signature check but Microsoft is retiring it; sign images in the pipeline with Notation or
  # cosign and verify at admission (Azure Policy / Ratify) for a long-term solution.
  trust_policy_enabled     = local.premium ? true : null
  retention_policy_in_days = local.premium ? 30 : null

  dynamic "network_rule_set" {
    for_each = local.premium && length(var.allowed_ip_ranges) > 0 ? [1] : []

    content {
      default_action = "Deny"

      dynamic "ip_rule" {
        for_each = var.allowed_ip_ranges

        content {
          action   = "Allow"
          ip_range = ip_rule.value
        }
      }
    }
  }

  tags = var.tags
}

# The kubelet identity pulls images; no image pull secret is needed in the cluster.
resource "azurerm_role_assignment" "aks_pull" {
  scope                            = azurerm_container_registry.this.id
  role_definition_name             = "AcrPull"
  principal_id                     = var.aks_kubelet_object_id
  principal_type                   = "ServicePrincipal"
  skip_service_principal_aad_check = true
}
