# Network layout
#   vnet
#   |- snet-aks        nodes (Azure CNI overlay: pods use a separate overlay CIDR, not this subnet)
#   |- snet-pe         private endpoints (Key Vault)
# Both subnets have an NSG. Only the AKS subnet accepts internet traffic, and only HTTP(S) for the
# ingress controller.

resource "azurerm_virtual_network" "this" {
  name                = "vnet-${var.name}"
  location            = var.location
  resource_group_name = var.resource_group_name
  address_space       = var.vnet_address_space
  tags                = var.tags
}

resource "azurerm_subnet" "aks" {
  name                 = "snet-aks"
  resource_group_name  = var.resource_group_name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [var.aks_subnet_cidr]

  # Lets the node pools reach Key Vault and ACR over the Azure backbone. The Key Vault module
  # allows this subnet in its firewall, which is how the Secrets Store CSI driver (running on the
  # nodes) reads secrets while the vault firewall stays on "deny".
  service_endpoints = ["Microsoft.KeyVault", "Microsoft.ContainerRegistry"]
}

resource "azurerm_subnet" "private_endpoints" {
  name                 = "snet-pe"
  resource_group_name  = var.resource_group_name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [var.private_endpoints_subnet_cidr]

  # Apply NSG rules to private endpoint traffic.
  private_endpoint_network_policies = "Enabled"
}

resource "azurerm_network_security_group" "aks" {
  name                = "nsg-${var.name}-aks"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_network_security_group" "private_endpoints" {
  name                = "nsg-${var.name}-pe"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

# The default NSG rules already allow VNet and Azure Load Balancer inbound and deny the rest.
# These two rules open the public ingress ports for the ingress-nginx load balancer.
resource "azurerm_network_security_rule" "aks_https_inbound" {
  name                        = "allow-https-inbound"
  priority                    = 100
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_port_range           = "*"
  destination_port_range      = "443"
  source_address_prefix       = "Internet"
  destination_address_prefix  = var.create_ingress_public_ip ? azurerm_public_ip.ingress[0].ip_address : "*"
  resource_group_name         = var.resource_group_name
  network_security_group_name = azurerm_network_security_group.aks.name
}

resource "azurerm_network_security_rule" "aks_http_inbound" {
  #checkov:skip=CKV_AZURE_160:Port 80 is required for the cert-manager ACME HTTP-01 challenge and the HTTP to HTTPS redirect; ingress-nginx redirects all other HTTP traffic.
  name                        = "allow-http-inbound"
  priority                    = 110
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_port_range           = "*"
  destination_port_range      = "80"
  source_address_prefix       = "Internet"
  destination_address_prefix  = var.create_ingress_public_ip ? azurerm_public_ip.ingress[0].ip_address : "*"
  resource_group_name         = var.resource_group_name
  network_security_group_name = azurerm_network_security_group.aks.name
}

resource "azurerm_subnet_network_security_group_association" "aks" {
  subnet_id                 = azurerm_subnet.aks.id
  network_security_group_id = azurerm_network_security_group.aks.id
}

resource "azurerm_subnet_network_security_group_association" "private_endpoints" {
  subnet_id                 = azurerm_subnet.private_endpoints.id
  network_security_group_id = azurerm_network_security_group.private_endpoints.id
}

# Static public IP for the ingress-nginx Service (type LoadBalancer). Keeping it outside the AKS
# node resource group means it survives a cluster rebuild, so DNS records stay valid.
resource "azurerm_public_ip" "ingress" {
  count = var.create_ingress_public_ip ? 1 : 0

  name                = "pip-${var.name}-ingress"
  location            = var.location
  resource_group_name = var.resource_group_name
  allocation_method   = "Static"
  sku                 = "Standard"
  zones               = var.zones
  domain_name_label   = var.ingress_dns_label
  tags                = var.tags
}
