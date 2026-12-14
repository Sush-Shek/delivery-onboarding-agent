# Test / staging environment. Applied by .github/workflows/infra.yml, or locally with:
#   terraform workspace select -or-create test
#   terraform apply -var-file=env/test.tfvars -var github_repository=<owner>/<repo>

environment       = "test"
location          = "westeurope"
github_repository = "OWNER/delivery-onboarding-agent" # overridden by the pipeline (-var github_repository=...)
cost_center       = "engineering"

vnet_address_space = ["10.41.0.0/16"]

# Shared registry, see dev.tfvars.
create_acr                     = false
shared_acr_name                = "acrdoashared" # change: ACR names are globally unique
shared_acr_resource_group_name = "rg-doa-shared"

availability_zones    = ["1", "2", "3"]
aks_system_node_size  = "Standard_D2s_v5"
aks_system_node_count = 1
aks_node_size         = "Standard_D2s_v5"
aks_node_count        = 2
aks_max_node_count    = 3
aks_defender_enabled  = false

# aks_authorized_ip_ranges            = ["203.0.113.10/32"]
# keyvault_secrets_officer_object_ids = ["<your object id>"]

log_daily_quota_gb = 2
