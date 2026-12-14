# Production environment. Applied by .github/workflows/infra.yml, or locally with:
#   terraform workspace select -or-create prod
#   terraform apply -var-file=env/prod.tfvars -var github_repository=<owner>/<repo>
#
# Prod is locked down: no public Key Vault endpoint (private endpoint only) and, once you set
# aks_authorized_ip_ranges, an API server limited to known networks. Both need a runner or
# workstation with network line of sight; see docs/DEPLOYMENT.md, "Production network access".

environment       = "prod"
location          = "westeurope"
github_repository = "OWNER/delivery-onboarding-agent" # overridden by the pipeline (-var github_repository=...)
cost_center       = "engineering"

vnet_address_space = ["10.42.0.0/16"]

# Shared registry, see dev.tfvars (Premium is recommended when prod pulls from it: zone
# redundancy, retention and trust policy). Set create_acr = true for a dedicated Premium registry.
create_acr                     = false
shared_acr_name                = "acrdoashared" # change: ACR names are globally unique
shared_acr_resource_group_name = "rg-doa-shared"

availability_zones    = ["1", "2", "3"]
aks_system_node_size  = "Standard_D2s_v5"
aks_system_node_count = 3
aks_node_size         = "Standard_D4s_v5"
aks_node_count        = 3
aks_max_node_count    = 6
aks_defender_enabled  = true

# STRONGLY RECOMMENDED in prod (a plan warning reminds you): restrict the Kubernetes API server to
# the egress ranges of the CD runner and of your operators. GitHub-hosted runners change addresses,
# so this needs a self-hosted runner or GitHub larger runners with static IPs. Left empty, the API
# server stays reachable from the internet, protected only by Entra ID and Azure RBAC.
# aks_authorized_ip_ranges = ["203.0.113.10/32"]

# Optional (Premium registry that Terraform owns): restrict it to the same networks.
# acr_allowed_ip_ranges = ["203.0.113.10/32"]

# Key Vault has no public endpoint in prod, so Terraform cannot create secrets in it from a hosted
# runner (and a plan would fail reading them). Create anthropic-api-key, github-token and
# appinsights-connection-string from inside the network (docs/DEPLOYMENT.md, step 6). Set to true
# only when Terraform runs on a runner that can reach the private endpoint.
create_keyvault_secret_placeholders = false
# keyvault_secrets_officer_object_ids = ["<object id of the operator or group>"]

# Set to true in exactly one workspace per subscription to enable the subscription-wide Defender plan.
manage_defender_subscription_plan = false
