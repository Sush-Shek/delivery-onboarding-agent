# Key Vault (Azure RBAC authorization, purge protection, soft delete)
#   anthropic-api-key               placeholder, value set out of band (az keyvault secret set)
#   github-token                    placeholder, value set out of band (optional feature)
#   appinsights-connection-string   written by Terraform from the Application Insights resource
# Data plane access is granted with Azure roles: the Terraform identity gets "Secrets Officer"
# (to create the secrets), the application identity gets "Secrets User" (module "identity").

data "azurerm_client_config" "current" {}

resource "azurerm_key_vault" "this" {
  #checkov:skip=CKV_AZURE_189:Public access is disabled in prod (the root module enforces it); dev and test keep the public endpoint (Entra ID + Azure RBAC, optional IP allow-list) so that operators and hosted CI runners can seed secrets.
  #checkov:skip=CKV_AZURE_109:In dev and test the firewall default is Allow unless allowed_ip_ranges is set, because hosted CI runners have no stable IP; access is still Entra ID plus Azure RBAC only. Prod disables the public endpoint.
  #checkov:skip=CKV2_AZURE_32:A private endpoint is created in prod (private_endpoint_enabled); dev and test use the firewall with the AKS service endpoint to stay cheap.

  name                = var.name
  location            = var.location
  resource_group_name = var.resource_group_name
  tenant_id           = var.tenant_id
  sku_name            = "standard"

  rbac_authorization_enabled = true
  purge_protection_enabled   = true
  soft_delete_retention_days = var.soft_delete_retention_days

  public_network_access_enabled = var.public_network_access_enabled

  network_acls {
    default_action             = var.public_network_access_enabled ? var.firewall_default_action : "Deny"
    bypass                     = "AzureServices"
    ip_rules                   = var.allowed_ip_ranges
    virtual_network_subnet_ids = var.allowed_subnet_ids
  }

  tags = var.tags
}

# --- Terraform's own access (creates the secrets) ----------------------------------------------
resource "azurerm_role_assignment" "terraform_secrets_officer" {
  count = var.create_secret_placeholders || var.store_application_insights_connection_string ? 1 : 0

  scope                = azurerm_key_vault.this.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

# People who seed and rotate the application secrets.
resource "azurerm_role_assignment" "secrets_officers" {
  for_each = toset(var.secrets_officer_principal_ids)

  scope                = azurerm_key_vault.this.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = each.value
}

# Role assignments take a while to propagate; without the pause the first apply can fail with 403.
resource "time_sleep" "rbac_propagation" {
  count = var.create_secret_placeholders || var.store_application_insights_connection_string ? 1 : 0

  create_duration = "60s"

  depends_on = [azurerm_role_assignment.terraform_secrets_officer]
}

# --- Secrets ------------------------------------------------------------------------------------
resource "azurerm_key_vault_secret" "placeholder" {
  for_each = var.create_secret_placeholders ? toset(["anthropic-api-key", "github-token"]) : toset([])

  name            = each.key
  value           = "REPLACE-ME-set-with-az-keyvault-secret-set"
  key_vault_id    = azurerm_key_vault.this.id
  content_type    = "text/plain"
  expiration_date = var.secret_expiration_date

  lifecycle {
    # The real value is written out of band and must never be reverted or stored in state.
    ignore_changes = [value, expiration_date]
  }

  depends_on = [time_sleep.rbac_propagation]
}

resource "azurerm_key_vault_secret" "appinsights_connection_string" {
  count = var.store_application_insights_connection_string ? 1 : 0

  name            = "appinsights-connection-string"
  value           = var.application_insights_connection_string
  key_vault_id    = azurerm_key_vault.this.id
  content_type    = "text/plain"
  expiration_date = var.secret_expiration_date

  depends_on = [time_sleep.rbac_propagation]
}

# --- Private endpoint (optional, always on in prod) ---------------------------------------------
resource "azurerm_private_dns_zone" "vault" {
  count = var.private_endpoint_enabled ? 1 : 0

  name                = "privatelink.vaultcore.azure.net"
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "vault" {
  count = var.private_endpoint_enabled ? 1 : 0

  name                  = "link-${var.name}"
  resource_group_name   = var.resource_group_name
  private_dns_zone_name = azurerm_private_dns_zone.vault[0].name
  virtual_network_id    = var.vnet_id
  tags                  = var.tags
}

resource "azurerm_private_endpoint" "vault" {
  count = var.private_endpoint_enabled ? 1 : 0

  name                = "pe-${var.name}"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = var.private_endpoint_subnet_id
  tags                = var.tags

  private_service_connection {
    name                           = "psc-${var.name}"
    private_connection_resource_id = azurerm_key_vault.this.id
    subresource_names              = ["vault"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [azurerm_private_dns_zone.vault[0].id]
  }
}
