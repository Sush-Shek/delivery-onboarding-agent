# Application identity for Azure Workload Identity.
#   pod (label azure.workload.identity/use=true) -> service account (annotated with the client id)
#   -> federated credential (this module) -> user-assigned managed identity -> Key Vault Secrets User
# No secret is stored in the cluster for this trust relationship.
#
# The GitHub Actions -> Azure trust (OIDC app registration / deploy identity) is not created here;
# scripts/bootstrap_azure_oidc.sh creates it, because Terraform itself needs it to run in CI.

resource "azurerm_user_assigned_identity" "app" {
  name                = "id-${var.name}-app"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_federated_identity_credential" "app" {
  name                      = "aks-${var.namespace}-${var.service_account_name}"
  user_assigned_identity_id = azurerm_user_assigned_identity.app.id
  audience                  = ["api://AzureADTokenExchange"]
  issuer                    = var.oidc_issuer_url
  subject                   = "system:serviceaccount:${var.namespace}:${var.service_account_name}"
}

resource "azurerm_role_assignment" "key_vault_secrets_user" {
  scope                = var.key_vault_id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.app.principal_id
  principal_type       = "ServicePrincipal"
}
