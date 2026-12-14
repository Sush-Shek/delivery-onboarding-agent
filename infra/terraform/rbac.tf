# Access for people and for the CD pipeline. The OIDC trust that lets GitHub Actions log in to
# Azure is created by scripts/bootstrap_azure_oidc.sh; its object id is passed in through
# deploy_principal_object_ids so that Terraform can grant it just enough to deploy.

locals {
  acr_id = var.create_acr ? one(module.acr[*].id) : one(data.azurerm_container_registry.shared[*].id)
}

# Push images. Only for a registry owned by this stack: scripts/bootstrap_azure_oidc.sh already
# grants AcrPush on the shared registry, and a second identical assignment would be rejected.
resource "azurerm_role_assignment" "deploy_acr_push" {
  for_each = var.create_acr ? local.deploy_principal_ids : toset([])

  scope                = local.acr_id
  role_definition_name = "AcrPush"
  principal_id         = each.value
  principal_type       = "ServicePrincipal"
}

# Download the kubeconfig (az aks get-credentials).
resource "azurerm_role_assignment" "deploy_aks_cluster_user" {
  for_each = local.deploy_principal_ids

  scope                = module.aks.id
  role_definition_name = "Azure Kubernetes Service Cluster User Role"
  principal_id         = each.value
  principal_type       = "ServicePrincipal"
}

# helm upgrade --install creates the namespace and workloads. Cluster scope is needed because the
# namespace does not exist yet; tighten to the namespace scope (.../namespaces/onboarding) with
# the "Azure Kubernetes Service RBAC Admin" role once it does, if your policy requires it.
resource "azurerm_role_assignment" "deploy_aks_rbac_admin" {
  for_each = local.deploy_principal_ids

  scope                = module.aks.id
  role_definition_name = "Azure Kubernetes Service RBAC Cluster Admin"
  principal_id         = each.value
  principal_type       = "ServicePrincipal"
}

# Human cluster administrators (Azure RBAC; Kubernetes RBAC admin is granted by the AKS AAD block).
resource "azurerm_role_assignment" "admin_groups" {
  for_each = toset(var.aks_admin_group_object_ids)

  scope                = module.aks.id
  role_definition_name = "Azure Kubernetes Service RBAC Cluster Admin"
  principal_id         = each.value
  principal_type       = "Group"
}
