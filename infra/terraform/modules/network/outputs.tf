output "vnet_id" {
  description = "Resource id of the virtual network."
  value       = azurerm_virtual_network.this.id
}

output "aks_subnet_id" {
  description = "Resource id of the AKS node subnet."
  value       = azurerm_subnet.aks.id
}

output "private_endpoints_subnet_id" {
  description = "Resource id of the private endpoints subnet."
  value       = azurerm_subnet.private_endpoints.id
}

output "ingress_public_ip_id" {
  description = "Resource id of the ingress public IP (null when not created)."
  value       = one(azurerm_public_ip.ingress[*].id)
}

output "ingress_public_ip_name" {
  description = "Name of the ingress public IP (annotation service.beta.kubernetes.io/azure-pip-name; null when not created)."
  value       = one(azurerm_public_ip.ingress[*].name)
}

output "ingress_public_ip_address" {
  description = "Address of the ingress public IP (null when not created)."
  value       = one(azurerm_public_ip.ingress[*].ip_address)
}

output "ingress_fqdn" {
  description = "Azure-provided FQDN of the ingress public IP (null when no DNS label was set)."
  value       = one(azurerm_public_ip.ingress[*].fqdn)
}
