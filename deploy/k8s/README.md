# Kubernetes manifests and Azure mapping

There are no plain manifests in this folder. Everything that runs in the cluster is packaged as the Helm chart in [`deploy/helm/delivery-onboarding-agent`](../helm/delivery-onboarding-agent/README.md). This page shows how each chart resource connects to the Azure resources created by [`infra/terraform`](../../infra/README.md).

```text
Internet -> Azure public IP (module network, output ingress_public_ip)
         -> ingress-nginx Service (installed once per cluster, docs/DEPLOYMENT.md)
         -> Ingress (chart)  -- TLS certificate from cert-manager (Let's Encrypt)
         -> Service -> Deployment pods (namespace onboarding)
                          |- service account --federated--> user-assigned identity (module identity)
                          |                                   `- role: Key Vault Secrets User
                          |- CSI volume (SecretProviderClass) --> Key Vault (module keyvault)
                          |- sidecar collector --OTLP--> Application Insights (module observability)
                          `- image pulled by the kubelet identity (role AcrPull) from ACR (module acr / shared ACR)
```

| Chart resource | Azure resource (Terraform module) | Link |
|---|---|---|
| ServiceAccount `delivery-onboarding-agent` in namespace `onboarding` | User-assigned identity + federated credential (`identity`) | annotation `azure.workload.identity/client-id` = output `workload_identity_client_id`; federated subject `system:serviceaccount:onboarding:delivery-onboarding-agent`, issuer = AKS OIDC issuer (`aks`) |
| Pod label `azure.workload.identity/use: "true"` | AKS workload identity webhook (`aks`) | injects the projected token that the CSI driver exchanges for a Key Vault token |
| SecretProviderClass | Key Vault (`keyvault`) | `keyvaultName` = output `key_vault_name`; secrets `anthropic-api-key`, `github-token`, `appinsights-connection-string`; Key Vault secrets provider add-on with rotation (`aks`) |
| Sidecar OpenTelemetry Collector | Application Insights (`observability`) | connection string stored by Terraform in Key Vault secret `appinsights-connection-string` |
| Deployment image | Container registry (`acr` or the shared registry) | kubelet identity has `AcrPull`; no image pull secret |
| Ingress host | Ingress public IP and FQDN (`network`) | `ingress_fqdn` (`<label>.westeurope.cloudapp.azure.com`) or your own DNS record pointing at `ingress_public_ip` |
| NetworkPolicy | Cilium data plane on Azure CNI overlay (`aks`) | the policy is only enforced because Terraform enables `network_policy = "cilium"` |
| HPA, topology spread | User node pool autoscaler and zones (`aks`) | pods scale first, nodes follow (`aks_node_count` to `aks_max_node_count`) |
| Namespace `onboarding` | not managed by Terraform | created by `helm upgrade --install --create-namespace`; its name is part of the federated credential subject |

Cluster-wide components that are neither in the chart nor in Terraform (ingress-nginx, cert-manager and its ClusterIssuers) are installed once per cluster; see [`docs/DEPLOYMENT.md`](../../docs/DEPLOYMENT.md).
