# Infrastructure (Terraform)

Terraform for one environment of the delivery onboarding agent on Azure: network, AKS, container registry access, Key Vault, observability and the workload identity of the application. One Terraform workspace per environment (`dev`, `test`, `prod`); the end-to-end procedure is in [`docs/DEPLOYMENT.md`](../docs/DEPLOYMENT.md).

| | |
|---|---|
| Terraform | `>= 1.9` (cross-variable validation); CI uses 1.13 |
| Provider | `hashicorp/azurerm >= 4.70, < 5.0`, `hashicorp/time` |
| Backend | `azurerm` (partial configuration, filled with `-backend-config`, Entra ID authentication, no storage keys) |
| Root | [`infra/terraform`](terraform) |

## Layout

```text
infra/terraform/
  versions.tf  providers.tf  variables.tf  locals.tf  main.tf  rbac.tf  outputs.tf
  env/dev.tfvars  env/test.tfvars  env/prod.tfvars  env/backend.hcl.example
  modules/
    network/        VNet, AKS subnet, private endpoint subnet, NSGs, static ingress public IP
    aks/            cluster, system + user node pools, add-ons, control plane identity
    acr/            registry (optional, see "Container registry") and AcrPull for the kubelet identity
    keyvault/       vault, secrets, private endpoint, role assignments
    observability/  Log Analytics, Application Insights, diagnostic settings
    identity/       application identity, federated credential, Key Vault Secrets User
```

## What is created

| Module | Resources | Choices |
|---|---|---|
| `network` | VNet, `snet-aks`, `snet-pe`, two NSGs, Standard static public IP with optional DNS label | AKS subnet has Key Vault and ACR service endpoints; NSG opens 80/443 to the ingress IP only; private endpoint network policies enabled |
| `aks` | AKS, `system` and `user` node pools, user-assigned control plane identity | Azure CNI **overlay** with the **Cilium** data plane and policy engine (enforces the chart's NetworkPolicy), workload identity and OIDC issuer, Entra ID + **Azure RBAC**, **local accounts disabled**, Azure Policy add-on, Key Vault secrets provider with secret rotation, Container Insights, Defender for Containers profile, auto-upgrade channel `patch` and node image upgrades inside a Sunday 02:00 UTC window, system pool restricted to critical add-ons, user pool autoscaled |
| `acr` | Container registry, `AcrPull` for the kubelet identity | admin user and anonymous pull disabled; Premium in prod (zone redundancy, retention, trust policy), Standard elsewhere |
| `keyvault` | Key Vault, secrets, optional private endpoint and private DNS zone | RBAC authorization, purge protection, soft delete (7 days dev/test, 90 prod), `anthropic-api-key` and `github-token` as placeholders (`ignore_changes` on value), `appinsights-connection-string` written from Application Insights |
| `observability` | Log Analytics workspace, workspace-based Application Insights, diagnostic settings for AKS, Key Vault and (if created) ACR | `kube-audit-admin` instead of the much costlier `kube-audit`; optional daily ingestion cap |
| `identity` | User-assigned identity, federated credential, `Key Vault Secrets User` | subject `system:serviceaccount:onboarding:delivery-onboarding-agent`; must match the Helm chart |

The GitHub Actions to Azure trust (app registration with OIDC federated credentials) is **not** created here. `scripts/bootstrap_azure_oidc.sh` creates it, because Terraform itself needs it to run in CI. The object id it prints is passed in as `deploy_principal_object_ids` (the pipeline does this through the `DEPLOY_PRINCIPAL_OBJECT_ID` variable), and `rbac.tf` grants that identity `Azure Kubernetes Service Cluster User Role` and `Azure Kubernetes Service RBAC Cluster Admin` on the cluster so that `helm` can deploy.

## Environments

| | dev | test | prod |
|---|---|---|---|
| Node pools | 1 system + 1 user (autoscale 1-2), `Standard_B2ms`, no zones | 1 system + 2-3 user, `Standard_D2s_v5`, zones 1-3 | 3 system + 3-6 user (`Standard_D4s_v5`), zones 1-3 |
| AKS tier | Free | Free | Standard (financially backed SLA) |
| Registry (if created by Terraform) | Standard | Standard | Premium |
| Key Vault public endpoint | on (RBAC, optional IP allow-list) | on | **off**, private endpoint |
| Key Vault soft delete | 7 days | 7 days | 90 days |
| Defender for Containers profile | off | off | on |
| Log retention | 30 days, 1 GB/day cap | 30 days, 2 GB/day cap | 90 days |
| API server | open (Entra ID + RBAC) | open | restrict with `aks_authorized_ip_ranges` (a plan warning reminds you) |

Names derive from `delivery-onboarding-agent-<env>` plus a deterministic 5 character suffix (hash of subscription, project and environment) for globally unique names, for example `kv-doa-dev-1a2b3`. Every resource carries the tags `environment`, `project`, `managed-by=terraform`, `cost-center` and `source-repo`.

## Inputs

All variables have descriptions in [`variables.tf`](terraform/variables.tf). The ones you will touch:

| Variable | Default | Purpose |
|---|---|---|
| `environment` | none | `dev`, `test` or `prod`; must equal the Terraform workspace (enforced) |
| `github_repository` | none | `owner/name`; used for tags and the `github_oidc_subject` output (the pipeline passes it) |
| `location` | `westeurope` | region |
| `project`, `short_name`, `cost_center` | `delivery-onboarding-agent`, `doa`, `engineering` | naming and tags |
| `aks_node_size`, `aks_node_count`, `aks_max_node_count` | `Standard_D2s_v5`, 2, 4 | user pool size and autoscaler range |
| `aks_system_node_size`, `aks_system_node_count` | `Standard_D2s_v5`, 1 | system pool |
| `availability_zones` | `["1","2","3"]` | `[]` for sizes without zones (B-series) |
| `aks_authorized_ip_ranges` | `[]` | API server allow-list |
| `aks_admin_group_object_ids` | `[]` | Entra groups with cluster-admin |
| `deploy_principal_object_ids` | `[]` | CD identity (from the bootstrap script) |
| `create_acr`, `shared_acr_name`, `shared_acr_resource_group_name` | `true`, null, null | registry mode, see below |
| `keyvault_allowed_ip_ranges`, `keyvault_secrets_officer_object_ids` | `[]` | who may reach and write the vault in dev/test |
| `create_keyvault_secret_placeholders` | `true` | set `false` where Terraform cannot reach the vault (prod from a hosted runner) |
| `vnet_address_space` | `["10.40.0.0/16"]` | one `/16` per environment; must not overlap `192.168.0.0/16` (pods) or `172.16.0.0/16` (services) |

The files in [`terraform/env`](terraform/env) are committed on purpose and contain no secrets. Personal values (your IP address, your object id) go into a git-ignored `env/<name>.auto.tfvars`.

## Outputs

| Output | Used for |
|---|---|
| `resource_group_name`, `aks_name` | `az aks get-credentials` (GitHub variables `AKS_RESOURCE_GROUP`, `AKS_CLUSTER_NAME`) |
| `key_vault_name` | Helm `azure.keyVaultName`, `az keyvault secret set` |
| `workload_identity_client_id` | Helm `workloadIdentity.clientId` |
| `tenant_id` | Helm `azure.tenantId` |
| `acr_name`, `acr_login_server` | image repository |
| `ingress_public_ip`, `ingress_public_ip_name`, `ingress_fqdn` | ingress-nginx installation, DNS, Helm `ingress.host` |
| `application_insights_connection_string` (sensitive) | already stored in Key Vault; for manual use only |
| `github_oidc_subject` | expected subject of the GitHub federated credential for this environment |

## Container registry

The CD pipeline builds once, pushes to **one** registry (GitHub variable `ACR_NAME`) and promotes the same digest through dev, test and prod. That is the *shared registry* mode used by the committed tfvars:

* `create_acr = false`, `shared_acr_name`, `shared_acr_resource_group_name`: the registry is created once by hand before the bootstrap script (it needs a registry to grant `AcrPush` on). Terraform only grants each cluster's kubelet identity `AcrPull` on it.
* `create_acr = true` gives the environment its own registry (Standard, or Premium in prod). Use it when you do not use the shared promotion flow. `rbac.tf` then also grants `AcrPush` to the CD identity.

Content trust note: the registry's built-in trust policy (Docker Content Trust) is switched on for Premium, but Microsoft is retiring it. Images are signed keylessly with cosign in `cd.yml`, and the deploy jobs verify the signature before rolling out.

## Running Terraform

Normally the `Infrastructure` workflow runs it (plan on every pull request, apply by manual dispatch on `main`). Locally:

```bash
cd infra/terraform
az login
cp env/backend.hcl.example env/backend.hcl        # values printed by the bootstrap script
terraform init -backend-config=env/backend.hcl
terraform workspace select -or-create dev          # the workspace must match the environment
terraform plan  -var-file=env/dev.tfvars -var github_repository=<owner>/<repo>
terraform apply -var-file=env/dev.tfvars -var github_repository=<owner>/<repo>
```

The identity that applies needs `Contributor` and `Role Based Access Control Administrator` (or `User Access Administrator`) at subscription scope, because the modules create role assignments; the bootstrap script grants both. Backend access needs `Storage Blob Data Contributor` on the state account.

Static checks (no Azure access needed):

```bash
terraform fmt -check -recursive
terraform init -backend=false && terraform validate
checkov -d infra/terraform --framework terraform --config-file .checkov.yaml
```

The root `.gitignore` excludes `.terraform.lock.hcl`. Generate and commit it for every platform you run on (`terraform providers lock -platform=linux_amd64 -platform=windows_amd64 -platform=darwin_arm64`) once you want pinned provider versions; see `infra/terraform/.gitignore`.

## Security posture and deliberate Checkov exceptions

Inline `#checkov:skip=` comments carry the reason next to the code. Summary:

| Check | Where | Why |
|---|---|---|
| CKV_AZURE_160 | network NSG rule for port 80 | cert-manager HTTP-01 challenge and the HTTP to HTTPS redirect |
| CKV_AZURE_115 | AKS | a private cluster blocks hosted runners; enable `aks_private_cluster_enabled` with a self-hosted runner |
| CKV_AZURE_117, 226, 227 | AKS | customer-managed disk encryption, ephemeral OS disks and encryption at host are out of scope (VM-size and subscription feature dependent) |
| CKV_AZURE_139, 165, 166, 237 | ACR | public endpoint needed by hosted runners; geo-replication, quarantine (preview) and dedicated data endpoints not enabled |
| CKV_AZURE_163 | ACR | scanning happens in CI (Trivy) and through the subscription Defender plan |
| CKV_AZURE_164, 233 | ACR | enabled on Premium (prod) through variables; not offered on Standard |
| CKV_AZURE_189, 109, CKV2_AZURE_32 | Key Vault | dev/test keep a public endpoint (RBAC only, optional allow-list) so that hosted runners can seed secrets; prod has no public endpoint and uses a private endpoint |

Other controls: no admin user on the registry, no anonymous pull, local Kubernetes accounts disabled, no storage keys for state, no secret values in code or state (placeholders ignore changes; the only secret Terraform writes is the Application Insights connection string, which is in state because it is a sensitive output of a managed resource, so protect the state account accordingly).

## Known limitations

* The Key Vault data plane cannot be reached from a hosted runner when the public endpoint is off (prod). Create the three secrets from a machine inside the network, or run Terraform from a runner that can reach the private endpoint and set `create_keyvault_secret_placeholders = true`.
* The ingress controller, cert-manager and the `ClusterIssuer` are installed once per cluster outside Terraform (see `docs/DEPLOYMENT.md`).
* `manage_defender_subscription_plan` is a per-subscription singleton; enable it in exactly one workspace.
