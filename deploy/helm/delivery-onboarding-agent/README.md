# delivery-onboarding-agent Helm chart

Deploys the delivery onboarding agent (FastAPI, port 8080) to AKS.

| | |
|---|---|
| Chart version | `0.1.0` (`Chart.yaml`) |
| App version | `0.1.0`, used as the image tag when `image.tag` is empty |
| Kubernetes | 1.29+ |
| Cluster prerequisites | AKS with workload identity and the Key Vault secrets provider add-on (Terraform creates both), ingress-nginx, cert-manager with a `ClusterIssuer`, a NetworkPolicy engine (Cilium, created by Terraform) |

## What the chart creates

| Template | Resource | Notes |
|---|---|---|
| `deployment.yaml` | Deployment | non-root (uid 10001), read-only root filesystem, all capabilities dropped, seccomp `RuntimeDefault`, startup/liveness/readiness probes on `/healthz` and `/readyz`, topology spread over zones and nodes, `/tmp` emptyDir |
| `serviceaccount.yaml` | ServiceAccount | annotated for Azure Workload Identity (`azure.workload.identity/client-id`); pods carry `azure.workload.identity/use: "true"` |
| `secretproviderclass.yaml` | SecretProviderClass | pulls `anthropic-api-key` (always), `github-token` (optional) and `appinsights-connection-string` (sidecar mode) from Key Vault and syncs them to a Kubernetes Secret |
| `configmap.yaml` | ConfigMap | `APP_ENV`, `LOG_LEVEL`, `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_SERVICE_NAME`, `CACHE_BACKEND`, `AGENT_MODEL`, `AGENT_OFFLINE`, `AUDIT_LOG_PATH`, `WORKSPACE_ROOT` and optional extras |
| `service.yaml` | Service | ClusterIP, port 80 to the container port 8080 |
| `ingress.yaml` | Ingress | class `nginx`, TLS through cert-manager annotation, host from `ingress.host` |
| `hpa.yaml` | HorizontalPodAutoscaler | `autoscaling/v2`, CPU target 70 % |
| `pdb.yaml` | PodDisruptionBudget | `maxUnavailable: 1` (dev) or `minAvailable: 1` (test, prod) |
| `networkpolicy.yaml` | NetworkPolicy x2 | app: ingress only from the `ingress-nginx` namespace; egress DNS + TCP 443 (private ranges excluded) + OTel collector in `external` mode. Test pod: DNS and the app only |
| `otel-configmap.yaml` | ConfigMap | collector configuration (sidecar mode only) |
| `tests/test-connection.yaml` | Pod (`helm test`) | `curl --fail` against `/healthz` and `/readyz` through the Service |

## Values per environment

`values.yaml` holds the defaults; `values-dev.yaml`, `values-test.yaml` and `values-prod.yaml` override them.

| | dev | test | prod |
|---|---|---|---|
| Replicas (HPA min / max) | 1 / 2 | 2 / 3 | 2 / 6 |
| PodDisruptionBudget | maxUnavailable 1 | minAvailable 1 | minAvailable 1 |
| Resources (requests, limits) | 100m/256Mi, 500m/512Mi | 150m/256Mi, 750m/512Mi | 250m/384Mi, 1/768Mi |
| Log level | DEBUG | INFO | INFO |
| TLS issuer | `letsencrypt-staging` | `letsencrypt-prod` | `letsencrypt-prod` |
| Image tag | CD sets git SHA + digest | CD sets git SHA + digest | `0.1.0` pinned, CD overrides with SHA + digest |

Values that only the environment knows are placeholders and are overridden by the CD pipeline from the Terraform outputs:

| Value | Terraform output |
|---|---|
| `image.repository` | `acr_login_server` + `/delivery-onboarding-agent` |
| `image.tag`, `image.digest` | git SHA and digest of the signed image |
| `azure.tenantId` | `tenant_id` |
| `azure.keyVaultName` | `key_vault_name` |
| `workloadIdentity.clientId` | `workload_identity_client_id` |
| `ingress.host` | `ingress_fqdn` (or your own DNS name) |

`namespaceOverride` (`onboarding`) and `serviceAccount.name` (`delivery-onboarding-agent`) are pinned because the Azure federated credential trusts exactly `system:serviceaccount:onboarding:delivery-onboarding-agent`. Change them only together with the Terraform `identity` module.

## Design decisions

### Secrets: Key Vault to environment variables

The application reads `ANTHROPIC_API_KEY` and `GITHUB_TOKEN` from environment variables. The chart keeps the values out of Helm, Git and the image:

1. The pod's service account is federated with a user-assigned managed identity that has the *Key Vault Secrets User* role.
2. The Secrets Store CSI driver (AKS add-on) mounts the `SecretProviderClass` volume. Mounting is what triggers the sync of a Kubernetes Secret named `<release>-secrets`.
3. The container reads the variables with `secretKeyRef`.

Rotated Key Vault values are picked up by the driver (rotation poll interval 2 minutes), but environment variables only change when pods restart: `kubectl rollout restart deployment/delivery-onboarding-agent -n onboarding`.

`GITHUB_TOKEN` is optional. Terraform creates a placeholder secret; enable the variable with `secrets.githubToken.enabled=true` only after a real token has been stored.

### OpenTelemetry (`otel.mode`)

| Mode | Behaviour |
|---|---|
| `sidecar` (default) | An OpenTelemetry Collector (contrib) container receives OTLP/HTTP on `127.0.0.1:4318` and exports traces, metrics and logs to Application Insights with the `azuremonitor` exporter. The connection string comes from Key Vault (`appinsights-connection-string`). |
| `external` | The application exports to `otel.endpoint`, a collector that already runs in the cluster. The NetworkPolicy opens egress to it. |
| `none` | No endpoint is passed; the application falls back to its own default (console exporter in dev, none elsewhere). |

Why a sidecar by default: Azure Monitor has no OTLP ingestion endpoint of its own, so something must translate OTLP/HTTP (the application contract) to Application Insights. A sidecar needs no shared infrastructure, keeps the connection string away from the application process and fails independently per pod. The cost is roughly 50m CPU and 96 MiB per pod. Switch to `external` when several workloads share one collector.

### Checkov exceptions

Checkov's Kubernetes checks pass for all three values files. Two checks are skipped by annotation on the Deployment, with the reason in the annotation:

* `CKV_K8S_35` (prefer secrets as files): the application contract requires environment variables. The values are never in the chart or the image.
* `CKV_K8S_43` (image by digest): images are pinned by immutable tag; CD additionally sets `image.digest`, which the chart renders as `repo@sha256:...`.

The `helm test` pod skips the liveness and readiness probe checks (short-lived) and the digest check.

## Operations

```bash
# Lint and render (what CI does)
for f in values-dev values-test values-prod; do
  helm lint deploy/helm/delivery-onboarding-agent --strict -f deploy/helm/delivery-onboarding-agent/$f.yaml
done
helm template delivery-onboarding-agent deploy/helm/delivery-onboarding-agent \
  -f deploy/helm/delivery-onboarding-agent/values-prod.yaml -n onboarding

# Install or upgrade (CD runs the same with --atomic --wait and --set-string overrides)
helm upgrade --install delivery-onboarding-agent deploy/helm/delivery-onboarding-agent \
  -n onboarding --create-namespace -f deploy/helm/delivery-onboarding-agent/values-dev.yaml \
  --set-string image.repository=<acr>.azurecr.io/delivery-onboarding-agent \
  --set-string image.tag=<git-sha> \
  --set-string azure.tenantId=<tenant-id> --set-string azure.keyVaultName=<key-vault> \
  --set-string workloadIdentity.clientId=<client-id> --set-string ingress.host=<fqdn>

helm test delivery-onboarding-agent -n onboarding
helm history delivery-onboarding-agent -n onboarding
helm rollback delivery-onboarding-agent <revision> -n onboarding --wait
```

Checkov: `checkov -d deploy/helm --framework helm` (see `.checkov.yaml`).
