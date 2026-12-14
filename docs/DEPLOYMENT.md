# Deployment guide

End-to-end procedure to run the delivery onboarding agent on Azure: one-time bootstrap, infrastructure with Terraform, the delivery pipeline, Helm, verification, rollback, scaling, cost and teardown.

Reading order for a first deployment: sections 1 to 8, then 9 to confirm it works. Sections 10 to 14 are reference.

```text
 you ──(1-3)──> shared ACR + GitHub OIDC trust + Terraform state      (once per repository)
 you ──(4)───> Terraform ──> RG, VNet, AKS, Key Vault, identity, logs (once per environment)
 you ──(5)───> ingress-nginx + cert-manager                           (once per cluster)
 you ──(6)───> secrets into Key Vault                                 (once, then on rotation)
 CI/CD ─(8)──> build, scan, sign ──> dev ──> test ──> prod (approval) (every merge to main)
```

References: [`infra/README.md`](../infra/README.md) (Terraform), [`deploy/helm/delivery-onboarding-agent/README.md`](../deploy/helm/delivery-onboarding-agent/README.md) (chart), [`deploy/k8s/README.md`](../deploy/k8s/README.md) (chart to Azure mapping), `docs/PIPELINE.md` and `docs/CONTRACT.md` (pipeline and shared contract).

## 1. Prerequisites

| Need | Details |
|---|---|
| Azure subscription | `Owner`, or `Contributor` plus `User Access Administrator`, for the person who runs the bootstrap. Enough vCPU quota in the region: dev 4 (B-series), test 6-8 (DSv5), prod 18-30 (DSv5) |
| Tools | Azure CLI 2.60+, Terraform 1.9+ (CI uses 1.13), kubectl and kubelogin (`az aks install-cli`), Helm 3.x (4.x also works), GitHub CLI (`gh`), `jq` |
| GitHub | the repository, admin rights on it, GitHub Environments `dev`, `test`, `prod` (created in step 3) |
| Anthropic | an API key (`ANTHROPIC_API_KEY`); optional GitHub token for the push feature |
| DNS (optional) | a domain you control; otherwise the Azure-provided `*.cloudapp.azure.com` name is used |

Register the resource providers once per subscription:

```bash
az login
az account set --subscription <subscription-id>
for ns in Microsoft.ContainerService Microsoft.Compute Microsoft.Network Microsoft.Storage \
          Microsoft.KeyVault Microsoft.ContainerRegistry Microsoft.OperationalInsights \
          Microsoft.Insights Microsoft.ManagedIdentity Microsoft.PolicyInsights \
          Microsoft.Security Microsoft.Authorization; do
  az provider register --namespace "$ns" --wait
done
```

## 2. Create the shared container registry

The pipeline builds the image once, pushes it to one registry and promotes the same digest to every environment, so the registry exists before the environments. The bootstrap script needs it (it grants the pipeline `AcrPush` on it).

```bash
az group create --name rg-doa-shared --location westeurope
# ACR names are global: lowercase letters and digits only, 5-50 characters.
az acr create --resource-group rg-doa-shared --name <acrname> --sku Standard --admin-enabled false
```

Use `--sku Premium` if you want zone redundancy, retention and the trust policy. Keep the admin user disabled: access is Entra ID only.

Put the registry name into `shared_acr_name` and the resource group into `shared_acr_resource_group_name` in `infra/terraform/env/{dev,test,prod}.tfvars`. Prefer to give each environment its own registry instead? Set `create_acr = true` there; the rest of this guide then uses that registry per environment (`acr_login_server` output), and the pipeline variable `ACR_NAME` must point at the one the pipeline pushes to.

## 3. Bootstrap GitHub to Azure (OIDC, no stored credentials)

`scripts/bootstrap_azure_oidc.sh` is idempotent. It creates the app registration and service principal, role assignments (`Contributor` and `Role Based Access Control Administrator` on the subscription, `AcrPush` on the registry), federated credentials for `repo:<owner>/<repo>:environment:<env>` (dev, test, prod, release), `ref:refs/heads/main` and `pull_request`, and the Terraform state resource group, storage account (Entra ID only, versioned, soft delete) and container.

```bash
./scripts/bootstrap_azure_oidc.sh --acr-name <acrname> --github-repo <owner>/<repo>
```

It prints the `gh` commands that store the identifiers (`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `ACR_NAME`, `TF_STATE_*`, `DEPLOY_PRINCIPAL_OBJECT_ID`) and the commands that create the GitHub environments. Run them as printed. None of the values is a credential.

Then in GitHub, Settings, Environments:

* `prod`: add required reviewers and restrict deployment branches to `main`.
* `release`: restrict deployment tags to `v*`.

## 4. Provision an environment with Terraform

Do dev first, then test, then prod.

1. Review `infra/terraform/env/<env>.tfvars` (sizes, `shared_acr_name`, address space). For dev and test add your own object id so that you can write secrets later: create `infra/terraform/env/<env>.auto.tfvars` (git-ignored) containing `keyvault_secrets_officer_object_ids = ["<id>"]`, where the id is `az ad signed-in-user show --query id -o tsv`.
2. Run the pipeline: GitHub, Actions, **Infrastructure**, Run workflow, choose the environment and `mode: apply`. The plan is shown first; the apply job goes through the GitHub environment (approval for prod).
3. The job summary lists the values the delivery pipeline needs. Store them as **variables of the GitHub environment** of the same name:

| GitHub environment variable | Terraform output |
|---|---|
| `AKS_RESOURCE_GROUP` | `resource_group_name` |
| `AKS_CLUSTER_NAME` | `aks_name` |
| `KEY_VAULT_NAME` | `key_vault_name` |
| `WORKLOAD_IDENTITY_CLIENT_ID` | `workload_identity_client_id` |
| `INGRESS_HOST` | `ingress_fqdn`, or your own DNS name (section 7) |

Local alternative (same result, useful for the first run or debugging):

```bash
cd infra/terraform
cp env/backend.hcl.example env/backend.hcl          # values printed by the bootstrap script
terraform init -backend-config=env/backend.hcl
terraform workspace select -or-create dev
terraform apply -var-file=env/dev.tfvars -var github_repository=<owner>/<repo> \
  -var 'deploy_principal_object_ids=["<DEPLOY_PRINCIPAL_OBJECT_ID>"]'
terraform output
```

Notes:

* The workspace must match the environment; `main.tf` refuses to run otherwise.
* Applying creates role assignments, which is why the bootstrap grants `Role Based Access Control Administrator`.
* Role assignments take a minute to propagate. The Key Vault module waits 60 seconds before writing secrets; if an apply still fails with `403` on the vault, run it again.
* `terraform apply` takes about 10 to 15 minutes, mostly for AKS.

### Production network access

Prod is locked down by design, and that needs a network path:

| Control | Effect | What you need |
|---|---|---|
| Key Vault without public endpoint (private endpoint in `snet-pe`) | Terraform and operators cannot write secrets from a hosted runner or from your laptop | A machine that resolves the private endpoint: self-hosted runner or VM in the VNet (or a peered one), VPN, or Azure Bastion plus a jump VM |
| `aks_authorized_ip_ranges` (recommended, a plan warning reminds you) | `kubectl` and `helm` only work from listed addresses | A self-hosted runner or GitHub larger runners with static egress IPs for the CD, plus your operator ranges |

If you apply prod from a hosted runner, keep `create_keyvault_secret_placeholders = false` (the default in `prod.tfvars`) and create the secrets from inside the network (section 6). If your runner can reach the private endpoint, set it to `true` and Terraform manages the placeholders and the Application Insights secret.

## 5. Install the cluster add-ons (once per cluster)

Neither Terraform nor the chart installs the ingress controller or cert-manager. Run this as a cluster administrator (a member of an `aks_admin_group_object_ids` group, or grant yourself the role below).

```bash
RG=<resource_group_name>; AKS=<aks_name>
az role assignment create --assignee "$(az ad signed-in-user show --query id -o tsv)" \
  --role "Azure Kubernetes Service RBAC Cluster Admin" \
  --scope "$(az aks show -g "$RG" -n "$AKS" --query id -o tsv)"
az aks get-credentials -g "$RG" -n "$AKS" --overwrite-existing
kubelogin convert-kubeconfig -l azurecli        # local accounts are disabled: Entra ID login
kubectl get nodes
```

**ingress-nginx**, bound to the static public IP that Terraform created (`ingress_public_ip_name` output, same resource group):

```bash
helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx && helm repo update
helm upgrade --install ingress-nginx ingress-nginx/ingress-nginx -n ingress-nginx --create-namespace \
  --set controller.replicaCount=2 \
  --set controller.service.externalTrafficPolicy=Local \
  --set-string 'controller.service.annotations.service\.beta\.kubernetes\.io/azure-load-balancer-resource-group'="$RG" \
  --set-string 'controller.service.annotations.service\.beta\.kubernetes\.io/azure-pip-name'="<ingress_public_ip_name>" \
  --set-string 'controller.service.annotations.service\.beta\.kubernetes\.io/azure-load-balancer-health-probe-request-path'=/healthz
kubectl -n ingress-nginx get svc ingress-nginx-controller     # EXTERNAL-IP = ingress_public_ip
```

The chart's NetworkPolicy admits traffic from the namespace named `ingress-nginx` and the Ingress uses class `nginx`; both are values (`networkPolicy.ingressNamespace`, `ingress.className`) if you use something else. Upstream ingress-nginx has been announced as retired (best-effort maintenance only), so plan a move to a maintained controller or the Gateway API; the chart keeps the ingress class configurable for that reason.

**cert-manager** and Let's Encrypt issuers (HTTP-01 through port 80, which the NSG opens):

```bash
helm repo add jetstack https://charts.jetstack.io && helm repo update
helm upgrade --install cert-manager jetstack/cert-manager -n cert-manager --create-namespace --set crds.enabled=true

cat <<'YAML' | kubectl apply -f -
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata:
  name: letsencrypt-staging
spec:
  acme:
    server: https://acme-staging-v02.api.letsencrypt.org/directory
    email: you@example.com          # change: expiry notices go here
    privateKeySecretRef:
      name: letsencrypt-staging-account
    solvers:
      - http01:
          ingress:
            ingressClassName: nginx
---
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata:
  name: letsencrypt-prod
spec:
  acme:
    server: https://acme-v02.api.letsencrypt.org/directory
    email: you@example.com          # change
    privateKeySecretRef:
      name: letsencrypt-prod-account
    solvers:
      - http01:
          ingress:
            ingressClassName: nginx
YAML
```

**Namespace hardening (optional):** the chart's pods satisfy the `restricted` Pod Security Standard.

```bash
kubectl create namespace onboarding
kubectl label namespace onboarding pod-security.kubernetes.io/enforce=restricted
```

## 6. Put the secrets into Key Vault

Terraform creates the vault, the secrets as placeholders (never overwritten later: `ignore_changes` on the value) and, outside prod, the Application Insights connection string. You provide the real values, once.

You need the role `Key Vault Secrets Officer` on the vault (the `keyvault_secrets_officer_object_ids` variable assigns it) and, if you set `keyvault_allowed_ip_ranges`, an allowed IP address. In prod you also need a path to the private endpoint (section 4).

```bash
KV=<key_vault_name>

# Read without echo and without shell history, then store. The value is never written to a file.
read -rs ANTHROPIC_API_KEY && echo
az keyvault secret set --vault-name "$KV" --name anthropic-api-key --value "$ANTHROPIC_API_KEY" \
  --expires 2027-12-31T00:00:00Z --output none
unset ANTHROPIC_API_KEY

# Optional: lets the agent push generated projects to GitHub.
read -rs GITHUB_TOKEN && echo
az keyvault secret set --vault-name "$KV" --name github-token --value "$GITHUB_TOKEN" \
  --expires 2027-12-31T00:00:00Z --output none
unset GITHUB_TOKEN

# Only where Terraform did not write it (prod with create_keyvault_secret_placeholders = false):
az keyvault secret set --vault-name "$KV" --name appinsights-connection-string \
  --value "$(terraform -chdir=infra/terraform output -raw application_insights_connection_string)" --output none

az keyvault secret list --vault-name "$KV" --query "[].{name:name, expires:attributes.expires}" -o table
```

* Do this **before the first deployment**. Until the Anthropic key is real, the placeholder is not a valid key: set `config.agentOffline: "true"` in the values file to run the deterministic planner meanwhile.
* GitHub token: after storing a real value, set `secrets.githubToken.enabled: true` in `values-<env>.yaml` and merge. Otherwise the variable is not injected.
* Rotation: write a new value with `az keyvault secret set` (a new version). The CSI driver re-syncs within about 2 minutes, but environment variables only change when pods restart: `kubectl -n onboarding rollout restart deployment/delivery-onboarding-agent`. Rotate before the `--expires` date.

## 7. DNS and TLS

**Option A, no domain needed.** Terraform gives the ingress IP a DNS label. Use its FQDN as the host:

```bash
terraform -chdir=infra/terraform output -raw ingress_fqdn     # for example delivery-onboarding-agent-dev-1a2b3.westeurope.cloudapp.azure.com
```

Store it as the GitHub environment variable `INGRESS_HOST`.

**Option B, your own domain.** Create a record in your DNS zone and use the name as `INGRESS_HOST`: an `A` record to `ingress_public_ip`, or a `CNAME` to `ingress_fqdn`. Typical names: `onboarding-dev.<domain>`, `onboarding-test.<domain>`, `onboarding.<domain>`.

cert-manager requests the certificate when the Ingress is created (annotation `cert-manager.io/cluster-issuer`) and renews it automatically. dev uses `letsencrypt-staging` (browsers warn); switch `ingress.tls.clusterIssuer` in `values-dev.yaml` to `letsencrypt-prod` once DNS works. Check:

```bash
kubectl -n onboarding get certificate,order,challenge
curl -sSI https://<INGRESS_HOST>/healthz
```

## 8. Deploy with the pipeline

`.github/workflows/cd.yml` runs on every merge to `main` that touches more than documentation:

1. wait for the aggregate CI check of the same commit (lint, tests, security scans, Hadolint, Helm lint, Checkov, Trivy);
2. build the image from the `Dockerfile`, push `<acr>.azurecr.io/delivery-onboarding-agent:<git-sha>`, sign it keylessly with cosign;
3. deploy to **dev**, then **test**, then **prod** (approval on the `prod` environment). Each deploy logs in with OIDC, verifies the signature, runs `az aks get-credentials` and then

```bash
helm upgrade --install delivery-onboarding-agent deploy/helm/delivery-onboarding-agent \
  --namespace onboarding --create-namespace \
  --values deploy/helm/delivery-onboarding-agent/values-<env>.yaml \
  --set-string image.repository=<acr>.azurecr.io/delivery-onboarding-agent \
  --set-string image.tag=<git-sha> --set-string image.digest=<sha256:...> \
  --set-string azure.tenantId=<tenant> --set-string workloadIdentity.clientId=<client-id> \
  --set-string azure.keyVaultName=<key-vault> --set-string ingress.host=<INGRESS_HOST> \
  --atomic --wait --timeout 10m
```

4. smoke test `/healthz` and `/readyz`, and in prod `helm test`.

The deployed image is referenced by digest, so what was tested in dev and test is byte-for-byte what reaches prod. First deployment: merge to `main`, or Actions, **CD**, Run workflow, choose the environment to promote up to.

To deploy by hand (debugging, or before the pipeline is configured), run the same command from a workstation with cluster access and the values above.

## 9. Verify

```bash
NS=onboarding
kubectl -n $NS rollout status deployment/delivery-onboarding-agent
kubectl -n $NS get pods,svc,ingress,hpa,pdb,networkpolicy,secretproviderclass
helm -n $NS test delivery-onboarding-agent --logs          # curl /healthz and /readyz through the Service

# Workload identity: the webhook injected the federation variables and token volume
kubectl -n $NS get pod -l app.kubernetes.io/name=delivery-onboarding-agent \
  -o jsonpath='{.items[0].spec.containers[0].env[*].name}{"\n"}'
# Secrets: synced Kubernetes Secret exists and the CSI volume is mounted
kubectl -n $NS get secret delivery-onboarding-agent-secrets
kubectl -n $NS exec deploy/delivery-onboarding-agent -c app -- ls /mnt/secrets-store

# Through the ingress, with a valid certificate
curl -fsS https://<INGRESS_HOST>/healthz && curl -fsS https://<INGRESS_HOST>/readyz
# UI: https://<INGRESS_HOST>/    API: https://<INGRESS_HOST>/api/v1

# Logs (JSON; audit events carry logger "audit") and telemetry
kubectl -n $NS logs deploy/delivery-onboarding-agent -c app --tail=50
kubectl -n $NS logs deploy/delivery-onboarding-agent -c otel-collector --tail=20
```

Telemetry reaches Application Insights within a few minutes. In the portal (Application Insights, Logs): `requests | where timestamp > ago(15m) | summarize count() by resultCode`, and `traces | where timestamp > ago(15m) | take 20`. Container logs and cluster metrics are in the Log Analytics workspace (Container Insights).

## 10. Rollback

Pick the layer that broke.

| Symptom | Action |
|---|---|
| A deployment did not become ready | Nothing to do: `--atomic` already rolled the release back and the pipeline job failed |
| A deployment is ready but wrong | `helm -n onboarding history delivery-onboarding-agent`, then `helm -n onboarding rollback delivery-onboarding-agent <revision> --wait`. For a permanent fix revert the commit on `main`; the pipeline redeploys through dev, test, prod |
| Bad configuration only | Revert the values change; the ConfigMap checksum annotation rolls the pods |
| Bad secret value | Write the previous value back (`az keyvault secret set`), then `kubectl -n onboarding rollout restart deployment/delivery-onboarding-agent` |
| Bad infrastructure change | Revert the commit and apply again (Actions, **Infrastructure**). The state blob is versioned if the bootstrap script created the account, so an overwritten state can be restored from the previous blob version |

Images are immutable and stay in the registry, so a rollback never needs a rebuild. Roll back prod only after dev and test show the same fault, or use `helm rollback` for an immediate stop-gap.

## 11. Scaling

| What | How |
|---|---|
| Pods (automatic) | HPA on 70 % CPU. Range per environment: `autoscaling.minReplicas` / `maxReplicas` in `values-<env>.yaml` |
| Pods (manual burst) | `helm upgrade --reuse-values --set autoscaling.minReplicas=4` (do not use `kubectl scale`; the HPA overrides it) |
| Pod size | `resources` in `values-<env>.yaml`; keep requests close to real usage so the autoscaler decides well |
| Nodes (automatic) | cluster autoscaler on the `user` pool, between `aks_node_count` and `aks_max_node_count` |
| Node size or system pool | `aks_node_size`, `aks_system_node_size` in the tfvars; changing a size rotates the pool through a temporary pool |
| Disruption | `podDisruptionBudget` keeps at least one pod during node upgrades and drains |

The agent keeps sessions in memory (`CACHE_BACKEND=memory`), so with several replicas a user may hit a different pod between requests. Use `CACHE_BACKEND=redis` for shared state (build the image with `--build-arg INSTALL_REDIS=true`, set `config.cacheBackend` and `config.redisUrl`, and allow egress with `networkPolicy.egress.extraRules`).

## 12. Cost estimate

Order of magnitude for West Europe, pay-as-you-go, 24x7, USD per month, accuracy about plus or minus 30 %. Prices change; confirm with the Azure Pricing Calculator.

| Item | dev | test | prod |
|---|---|---|---|
| System node pool | 1 x B2ms, about 65 | 1 x D2s_v5, about 80 | 3 x D2s_v5, about 240 |
| User node pool (minimum) | 1 x B2ms, about 65 | 2 x D2s_v5, about 160 | 3 x D4s_v5, about 480 |
| Node OS disks (about 20 each) | 40 | 60 | 120 |
| AKS control plane | 0 (Free) | 0 (Free) | about 73 (Standard tier) |
| Load balancer and public IP | about 22 | about 22 | about 22 |
| Key Vault private endpoint | none | none | about 8 |
| Defender for Containers (about 7 per vCore) | off | off | about 125 |
| Log Analytics and Application Insights (about 2.8 per GB after the free allowance) | 5 to 10 | 10 to 20 | 30 to 90 |
| Key Vault, state storage, identities | below 2 | below 2 | below 2 |
| **Subtotal** | **about 200 to 210** | **about 330 to 345** | **about 1,100 to 1,160** |
| Shared registry | Standard about 20 (Premium about 50) shared by all environments | | |

All three environments running continuously come to roughly 1,700 per month. Levers, largest first:

* **Do not run what you are not using.** `az aks stop -g <rg> -n <cluster>` stops all nodes (billing stops for compute, the Free control plane costs nothing) and `az aks start` brings it back; schedule it for dev. `terraform destroy` for test between test cycles.
* **Right-size prod to the load.** Start with `Standard_D2s_v5` user nodes and 2 system nodes; the autoscaler grows the pool. This alone saves about 300.
* **Defender for Containers** is the biggest optional prod item; turn it off with `aks_defender_enabled = false` if Microsoft Defender for Cloud is not part of your controls.
* **Commit for prod:** a one-year savings plan or reservation for the baseline nodes typically saves 30 to 40 %.
* **Logs:** the daily caps (`log_daily_quota_gb`) bound dev and test. In prod tune Container Insights data collection and keep `kube-audit-admin` instead of `kube-audit`.
* **Registry:** one shared Standard registry for all environments.

## 13. Teardown

Order matters; the first two steps are safe to repeat.

```bash
# 1. Workload and ingress (removes the Azure load balancer rules and the certificate)
helm -n onboarding uninstall delivery-onboarding-agent
kubectl delete namespace onboarding
helm -n ingress-nginx uninstall ingress-nginx
helm -n cert-manager uninstall cert-manager

# 2. Infrastructure of one environment (Actions, Infrastructure, or locally)
cd infra/terraform
terraform workspace select dev
terraform destroy -var-file=env/dev.tfvars -var github_repository=<owner>/<repo>
terraform workspace select default && terraform workspace delete dev
```

* The resource group refuses to be deleted while it contains resources Terraform does not know about (provider setting `prevent_deletion_if_contains_resources`). Remove those first.
* Key Vault has purge protection: a destroyed vault stays soft-deleted for 7 days (dev, test) or 90 days (prod) and its name stays reserved. Re-applying the same environment recovers it automatically (`recover_soft_deleted_key_vaults`). The secrets come back with it.
* Not removed by Terraform: the shared registry (`rg-doa-shared`), the state storage account and the GitHub app registration. To finish: `az group delete -n rg-doa-shared`, `az group delete -n rg-doa-tfstate` and `az ad app delete --id <AZURE_CLIENT_ID>`. Delete the state account last, after every workspace has been destroyed.

## 14. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `terraform init` or plan fails with 403 on the state account | The identity lacks `Storage Blob Data Contributor` on the account, or the backend is not using Entra ID (`use_azuread_auth=true`, `ARM_USE_OIDC=true`) |
| Apply fails: workspace does not match environment | `terraform workspace select -or-create <environment>` |
| Apply fails with 403 writing Key Vault secrets | RBAC propagation (re-run), or no network path to the vault (prod, or an IP allow-list in dev/test) |
| Apply fails creating a role assignment | The identity lacks `Role Based Access Control Administrator` (rerun the bootstrap without `--no-rbac-admin`) |
| `kubectl` asks for a device login or returns Forbidden | Run `kubelogin convert-kubeconfig -l azurecli`; you need `Azure Kubernetes Service RBAC Cluster Admin` (or the Reader/Writer roles) |
| `kubectl` times out | Your IP is not in `aks_authorized_ip_ranges` |
| Pods stuck in `ContainerCreating`, event mentions the CSI driver or 403 | Federated credential subject does not match (`system:serviceaccount:onboarding:delivery-onboarding-agent`), wrong `workloadIdentity.clientId` or `azure.tenantId`, the identity lacks `Key Vault Secrets User`, or the vault firewall blocks the nodes |
| Pods in `CreateContainerConfigError`: secret not found | A Key Vault secret named in the SecretProviderClass does not exist (`anthropic-api-key`, `github-token` if enabled, `appinsights-connection-string` in sidecar mode) |
| `ImagePullBackOff` | The kubelet identity lacks `AcrPull` on the registry, or the tag or digest does not exist |
| Ingress has no address, or the certificate stays `False` | ingress-nginx not installed or not bound to the IP; DNS does not point at the ingress IP; port 80 blocked (HTTP-01 needs it); check `kubectl describe challenge -n onboarding` |
| 502/504 from the ingress right after deploy | Pods not ready yet; `kubectl -n onboarding describe pod`; the startup probe allows 60 seconds |
| `helm test` fails to resolve or connect | NetworkPolicy engine missing (Cilium is enabled by Terraform), or the test image cannot be pulled (mirror `test.image.repository` into the registry for restricted clusters) |
| No telemetry in Application Insights | Sidecar logs (`-c otel-collector`); the connection string secret is a placeholder; egress 443 blocked |
