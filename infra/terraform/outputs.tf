output "resource_group_name" {
  description = "Resource group of the environment."
  value       = azurerm_resource_group.this.name
}

output "tenant_id" {
  description = "Microsoft Entra tenant id (Helm value azure.tenantId)."
  value       = data.azurerm_client_config.current.tenant_id
}

output "aks_name" {
  description = "AKS cluster name (az aks get-credentials --name)."
  value       = module.aks.name
}

output "aks_oidc_issuer_url" {
  description = "OIDC issuer of the cluster, the issuer of the workload identity federated credential."
  value       = module.aks.oidc_issuer_url
}

output "acr_name" {
  description = "Container registry name."
  value       = var.create_acr ? one(module.acr[*].name) : var.shared_acr_name
}

output "acr_login_server" {
  description = "Container registry login server (Helm value image.repository prefix)."
  value       = var.create_acr ? one(module.acr[*].login_server) : one(data.azurerm_container_registry.shared[*].login_server)
}

output "key_vault_name" {
  description = "Key Vault name (Helm value azure.keyVaultName; az keyvault secret set --vault-name)."
  value       = module.keyvault.name
}

output "key_vault_uri" {
  description = "Key Vault URI."
  value       = module.keyvault.vault_uri
}

output "application_insights_connection_string" {
  description = "Application Insights connection string (already stored in Key Vault as appinsights-connection-string)."
  value       = module.observability.application_insights_connection_string
  sensitive   = true
}

output "workload_identity_client_id" {
  description = "Client id of the application identity (Helm value workloadIdentity.clientId)."
  value       = module.identity.client_id
}

output "ingress_public_ip" {
  description = "Static public IP for the ingress-nginx load balancer (null when not created)."
  value       = module.network.ingress_public_ip_address
}

output "ingress_public_ip_name" {
  description = "Name of the ingress public IP, for the ingress-nginx annotation service.beta.kubernetes.io/azure-pip-name (null when not created)."
  value       = module.network.ingress_public_ip_name
}

output "ingress_fqdn" {
  description = "Azure-provided FQDN of the ingress IP; a ready-to-use host name for Helm value ingress.host."
  value       = module.network.ingress_fqdn
}

output "ingress_public_ip_resource_group" {
  description = "Resource group of the ingress IP, needed by the ingress-nginx annotation service.beta.kubernetes.io/azure-load-balancer-resource-group."
  value       = azurerm_resource_group.this.name
}

output "github_oidc_subject" {
  description = "Subject of the GitHub Actions OIDC token for this environment (the federated credential created by the bootstrap script must match it)."
  value       = "repo:${var.github_repository}:environment:${var.environment}"
}
