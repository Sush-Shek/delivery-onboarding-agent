# Development environment. Applied by .github/workflows/infra.yml, or locally with:
#   terraform workspace select -or-create dev
#   terraform apply -var-file=env/dev.tfvars -var github_repository=<owner>/<repo>
# Do not put secrets here. Personal values (your IP, your object id) belong in a git-ignored
# env/dev.auto.tfvars.

environment       = "dev"
location          = "westeurope"
github_repository = "OWNER/delivery-onboarding-agent" # overridden by the pipeline (-var github_repository=...)
cost_center       = "engineering"

vnet_address_space = ["10.40.0.0/16"]

# Container registry: the CD pipeline builds once and pushes to ONE registry (repository variable
# ACR_NAME), then promotes the same digest to every environment. Create that registry before the
# bootstrap script (docs/DEPLOYMENT.md, step 2) and name it here; Terraform then only grants this
# cluster pull access. Set create_acr = true instead to give this environment its own registry.
create_acr                     = false
shared_acr_name                = "acrdoashared" # change: ACR names are globally unique
shared_acr_resource_group_name = "rg-doa-shared"

# Cheapest viable footprint: burstable nodes without zones, one system node + one user node.
# (B-series has no availability zone support, hence the empty list.)
availability_zones    = []
aks_system_node_size  = "Standard_B2ms"
aks_system_node_count = 1
aks_node_size         = "Standard_B2ms"
aks_node_count        = 1
aks_max_node_count    = 2
aks_defender_enabled  = false # billed per vCore; enable when you want to try it

# The API server is open to the internet in dev (Entra ID + Azure RBAC still apply). Restrict it
# when you can: aks_authorized_ip_ranges = ["203.0.113.10/32"]

# Key Vault: public endpoint, open to authenticated callers because hosted runners have no stable
# IP. Setting keyvault_allowed_ip_ranges switches the firewall to deny-by-default.
# Give yourself the right to run `az keyvault secret set`:
#   keyvault_secrets_officer_object_ids = ["<your object id>"]   # az ad signed-in-user show --query id -o tsv

log_daily_quota_gb = 1
