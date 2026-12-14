#!/usr/bin/env bash
# One-time bootstrap that lets GitHub Actions deploy to Azure without any stored credential.
#
# Creates (idempotently, safe to re-run):
#   * a Microsoft Entra app registration and service principal,
#   * Azure role assignments: Contributor (and, unless disabled, Role Based Access Control
#     Administrator) on the subscription or one resource group, AcrPush on the registry, and
#     Storage Blob Data Contributor on the Terraform state account,
#   * federated credentials (GitHub OIDC) for repo:<owner>/<repo>:environment:<env> for every
#     environment, :ref:refs/heads/main and :pull_request,
#   * the Terraform state resource group, storage account and container.
# It then prints the exact `gh` commands that store the identifiers in GitHub. Nothing secret is
# created: OIDC federation has no client secret.
#
# Prerequisites: Azure CLI logged in (`az login`) as someone who can create app registrations and
# assign roles (Owner or User Access Administrator on the scope). Works in bash on Linux, macOS,
# WSL, Azure Cloud Shell and Git Bash.
set -euo pipefail

# Git Bash would otherwise rewrite resource ids such as /subscriptions/... into Windows paths.
export MSYS_NO_PATHCONV=1
export AZURE_CORE_ONLY_SHOW_ERRORS=1

readonly ISSUER="https://token.actions.githubusercontent.com"
readonly AUDIENCE="api://AzureADTokenExchange"

usage() {
  cat <<'USAGE'
Usage: bootstrap_azure_oidc.sh --acr-name NAME [options]

Required:
  --acr-name NAME               Azure Container Registry that receives the images (AcrPush).

Options (defaults in brackets):
  --github-repo OWNER/REPO      Repository that deploys [derived from git remote "origin"].
  --app-name NAME               App registration display name [delivery-onboarding-agent-github].
  --subscription-id ID          Azure subscription [the current az subscription].
  --scope-resource-group NAME   Grant Contributor on this resource group instead of the whole
                                subscription. Terraform then cannot create the per-environment
                                resource groups, so use it only for a pre-created group.
  --environments "LIST"         Space separated GitHub environments that get a federated
                                credential ["dev test prod release"]. "release" is used by
                                release.yml, whose tag trigger cannot be matched by a subject.
  --state-resource-group NAME   Resource group of the Terraform state [rg-doa-tfstate].
  --state-storage-account NAME  Storage account of the state, 3-24 lowercase letters/digits
                                [stdoatfstate + 6 hex characters derived from the subscription].
  --state-container NAME        Blob container of the state [tfstate].
  --location REGION             Region for the state resource group and account [westeurope].
  --no-rbac-admin               Do not grant Role Based Access Control Administrator. The
                                Terraform modules create role assignments, so apply fails without
                                it; only use this if another identity applies the infrastructure.
  --no-pull-request-credential  Do not create the :pull_request federated credential. Pull request
                                plans in infra.yml then cannot authenticate; use this if you do
                                not want pull request workflows to hold Azure access.
  -h, --help                    Show this help.
USAGE
}

log() { printf '==> %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

# Run a command up to $1 times with $2 seconds between attempts. Entra and ARM are eventually
# consistent: a new service principal is not immediately usable in role assignments.
retry() {
  local attempts="$1" delay="$2" attempt=1
  shift 2
  until "$@"; do
    if [ "$attempt" -ge "$attempts" ]; then
      return 1
    fi
    printf '    not ready yet (%s/%s), retrying in %ss\n' "$attempt" "$attempts" "$delay" >&2
    sleep "$delay"
    attempt=$((attempt + 1))
  done
}

# az prints "None" for a null value in tsv output; normalise it to an empty string. Errors are
# treated as "not found" so that lookups can drive the create-if-missing logic.
tsv() {
  local out
  out="$("$@" --output tsv 2> /dev/null || true)"
  if [ "$out" = "None" ]; then
    out=""
  fi
  printf '%s' "$out"
}

short_hash() {
  if command -v sha1sum > /dev/null 2>&1; then
    printf '%s' "$1" | sha1sum | cut -c1-6
  else
    printf '%s' "$1" | shasum -a 1 | cut -c1-6
  fi
}

default_repo() {
  local url
  url="$(git config --get remote.origin.url 2> /dev/null || true)"
  url="${url%.git}"
  case "$url" in
    https://github.com/*) printf '%s' "${url#https://github.com/}" ;;
    git@github.com:*) printf '%s' "${url#git@github.com:}" ;;
    *) printf '' ;;
  esac
}

# ---- Parameters ----------------------------------------------------------------------------
GITHUB_REPO=""
APP_NAME="delivery-onboarding-agent-github"
SUBSCRIPTION_ID=""
SCOPE_RG=""
ACR_NAME=""
ENVIRONMENTS="dev test prod release"
STATE_RG="rg-doa-tfstate"
STATE_SA=""
STATE_CONTAINER="tfstate"
LOCATION="westeurope"
GRANT_RBAC_ADMIN="true"
PULL_REQUEST_CREDENTIAL="true"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --github-repo) GITHUB_REPO="${2:?--github-repo needs a value}"; shift 2 ;;
    --app-name) APP_NAME="${2:?--app-name needs a value}"; shift 2 ;;
    --subscription-id) SUBSCRIPTION_ID="${2:?--subscription-id needs a value}"; shift 2 ;;
    --scope-resource-group) SCOPE_RG="${2:?--scope-resource-group needs a value}"; shift 2 ;;
    --acr-name) ACR_NAME="${2:?--acr-name needs a value}"; shift 2 ;;
    --environments) ENVIRONMENTS="${2:?--environments needs a value}"; shift 2 ;;
    --state-resource-group) STATE_RG="${2:?--state-resource-group needs a value}"; shift 2 ;;
    --state-storage-account) STATE_SA="${2:?--state-storage-account needs a value}"; shift 2 ;;
    --state-container) STATE_CONTAINER="${2:?--state-container needs a value}"; shift 2 ;;
    --location) LOCATION="${2:?--location needs a value}"; shift 2 ;;
    --no-rbac-admin) GRANT_RBAC_ADMIN="false"; shift ;;
    --no-pull-request-credential) PULL_REQUEST_CREDENTIAL="false"; shift ;;
    -h | --help) usage; exit 0 ;;
    *) printf 'unknown option: %s\n\n' "$1" >&2; usage >&2; exit 2 ;;
  esac
done

command -v az > /dev/null 2>&1 || die "Azure CLI (az) is not installed"
az account show > /dev/null 2>&1 || die "not logged in: run 'az login' first"

if [ -z "$ACR_NAME" ]; then
  usage >&2
  die "--acr-name is required"
fi
if [ -z "$GITHUB_REPO" ]; then
  GITHUB_REPO="$(default_repo)"
fi
if ! [[ "$GITHUB_REPO" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then
  die "--github-repo must look like OWNER/REPO (got '${GITHUB_REPO}')"
fi

if [ -n "$SUBSCRIPTION_ID" ]; then
  az account set --subscription "$SUBSCRIPTION_ID"
fi
SUBSCRIPTION_ID="$(az account show --query id --output tsv)"
TENANT_ID="$(az account show --query tenantId --output tsv)"

if [ -z "$STATE_SA" ]; then
  STATE_SA="stdoatfstate$(short_hash "$SUBSCRIPTION_ID")"
fi
if ! [[ "$STATE_SA" =~ ^[a-z0-9]{3,24}$ ]]; then
  die "--state-storage-account must be 3-24 lowercase letters or digits (got '${STATE_SA}')"
fi

SCOPE="/subscriptions/${SUBSCRIPTION_ID}"
if [ -n "$SCOPE_RG" ]; then
  SCOPE="${SCOPE}/resourceGroups/${SCOPE_RG}"
fi

log "GitHub repository : ${GITHUB_REPO}"
log "Subscription      : ${SUBSCRIPTION_ID} (tenant ${TENANT_ID})"
log "Role scope        : ${SCOPE}"

# ---- Entra app registration and service principal ------------------------------------------
log "App registration '${APP_NAME}'"
APP_ID="$(tsv az ad app list --display-name "$APP_NAME" --query "[0].appId")"
if [ -z "$APP_ID" ]; then
  APP_ID="$(az ad app create --display-name "$APP_NAME" --sign-in-audience AzureADMyOrg \
    --query appId --output tsv)"
  echo "    created ${APP_ID}"
else
  echo "    exists  ${APP_ID}"
fi
APP_OBJECT_ID="$(az ad app show --id "$APP_ID" --query id --output tsv)"

log "Service principal"
SP_OBJECT_ID="$(tsv az ad sp list --filter "appId eq '${APP_ID}'" --query "[0].id")"
if [ -z "$SP_OBJECT_ID" ]; then
  SP_OBJECT_ID="$(az ad sp create --id "$APP_ID" --query id --output tsv)"
  echo "    created ${SP_OBJECT_ID}"
else
  echo "    exists  ${SP_OBJECT_ID}"
fi

# ---- Role assignments ----------------------------------------------------------------------
ensure_role() {
  local role="$1" scope="$2" existing
  existing="$(tsv az role assignment list --assignee "$SP_OBJECT_ID" --role "$role" \
    --scope "$scope" --query "[0].id")"
  if [ -n "$existing" ]; then
    echo "    exists  ${role} on ${scope}"
    return 0
  fi
  retry 8 15 az role assignment create --assignee-object-id "$SP_OBJECT_ID" \
    --assignee-principal-type ServicePrincipal --role "$role" --scope "$scope" --output none
  echo "    granted ${role} on ${scope}"
}

log "Role assignments"
ensure_role "Contributor" "$SCOPE"
if [ "$GRANT_RBAC_ADMIN" = "true" ]; then
  # Terraform creates role assignments (AcrPull, Key Vault roles, the deploy roles in rbac.tf),
  # which Contributor is not allowed to do.
  ensure_role "Role Based Access Control Administrator" "$SCOPE"
fi
ACR_ID="$(az acr show --name "$ACR_NAME" --query id --output tsv)" \
  || die "container registry '${ACR_NAME}' not found in subscription ${SUBSCRIPTION_ID}"
ensure_role "AcrPush" "$ACR_ID"

# ---- Federated credentials -----------------------------------------------------------------
ensure_federated_credential() {
  local name="$1" subject="$2" description="$3" existing file arg
  existing="$(tsv az ad app federated-credential list --id "$APP_OBJECT_ID" \
    --query "[?name=='${name}'].id | [0]")"
  if [ -n "$existing" ]; then
    echo "    exists  ${name} (${subject})"
    return 0
  fi
  file="$(mktemp)"
  cat > "$file" <<JSON
{
  "name": "${name}",
  "issuer": "${ISSUER}",
  "subject": "${subject}",
  "description": "${description}",
  "audiences": ["${AUDIENCE}"]
}
JSON
  arg="$file"
  if command -v cygpath > /dev/null 2>&1; then
    arg="$(cygpath -w "$file")"
  fi
  if az ad app federated-credential create --id "$APP_OBJECT_ID" --parameters "$arg" --output none; then
    rm -f "$file"
    echo "    created ${name} (${subject})"
  else
    rm -f "$file"
    return 1
  fi
}

log "Federated credentials"
for env in $ENVIRONMENTS; do
  ensure_federated_credential "github-env-${env}" "repo:${GITHUB_REPO}:environment:${env}" \
    "GitHub Actions jobs that use the ${env} environment"
done
ensure_federated_credential "github-ref-main" "repo:${GITHUB_REPO}:ref:refs/heads/main" \
  "GitHub Actions jobs on main without an environment (image build)"
if [ "$PULL_REQUEST_CREDENTIAL" = "true" ]; then
  ensure_federated_credential "github-pull-request" "repo:${GITHUB_REPO}:pull_request" \
    "GitHub Actions pull request workflows (terraform plan)"
fi

# ---- Terraform state -----------------------------------------------------------------------
log "Terraform state: ${STATE_RG} / ${STATE_SA} / ${STATE_CONTAINER}"
az group create --name "$STATE_RG" --location "$LOCATION" --output none
if [ -z "$(tsv az storage account show --name "$STATE_SA" --resource-group "$STATE_RG" --query id)" ]; then
  # Entra-only access (no account keys), no public blobs, TLS 1.2, geo-redundant.
  az storage account create --name "$STATE_SA" --resource-group "$STATE_RG" --location "$LOCATION" \
    --kind StorageV2 --sku Standard_GRS --min-tls-version TLS1_2 --https-only true \
    --allow-blob-public-access false --allow-shared-key-access false --output none
  echo "    created storage account ${STATE_SA}"
else
  echo "    exists  storage account ${STATE_SA}"
fi
# Versioning and soft delete make an accidental state overwrite or deletion recoverable.
az storage account blob-service-properties update --account-name "$STATE_SA" \
  --resource-group "$STATE_RG" --enable-versioning true \
  --enable-delete-retention true --delete-retention-days 30 \
  --enable-container-delete-retention true --container-delete-retention-days 30 --output none
# Created through the management plane, so no data-plane role and no account key are needed.
az storage container-rm create --storage-account "$STATE_SA" --resource-group "$STATE_RG" \
  --name "$STATE_CONTAINER" --output none
echo "    container ${STATE_CONTAINER} ready"
STATE_SA_ID="$(az storage account show --name "$STATE_SA" --resource-group "$STATE_RG" \
  --query id --output tsv)"
ensure_role "Storage Blob Data Contributor" "$STATE_SA_ID"

# ---- Result --------------------------------------------------------------------------------
cat <<RESULT

================================================================================================
Done. Run these commands from a machine where 'gh' is authenticated as an admin of
${GITHUB_REPO}. None of the values is a secret credential (OIDC has no client secret).
================================================================================================

# Identity used by every workflow (repository level; same-named environment secrets override).
gh secret set AZURE_CLIENT_ID       --repo ${GITHUB_REPO} --body "${APP_ID}"
gh secret set AZURE_TENANT_ID       --repo ${GITHUB_REPO} --body "${TENANT_ID}"
gh secret set AZURE_SUBSCRIPTION_ID --repo ${GITHUB_REPO} --body "${SUBSCRIPTION_ID}"

# Registry and Terraform state.
gh variable set ACR_NAME           --repo ${GITHUB_REPO} --body "${ACR_NAME}"
gh variable set TF_STATE_RG        --repo ${GITHUB_REPO} --body "${STATE_RG}"
gh variable set TF_STATE_SA        --repo ${GITHUB_REPO} --body "${STATE_SA}"
gh variable set TF_STATE_CONTAINER --repo ${GITHUB_REPO} --body "${STATE_CONTAINER}"

# Object id of the CD identity: infra.yml passes it to Terraform as deploy_principal_object_ids
# so that Terraform grants it AcrPush and the AKS roles needed by cd.yml.
gh variable set DEPLOY_PRINCIPAL_OBJECT_ID --repo ${GITHUB_REPO} --body "${SP_OBJECT_ID}"

# GitHub environments (the names must match the federated credentials created above).
RESULT
for env in $ENVIRONMENTS; do
  echo "gh api --method PUT repos/${GITHUB_REPO}/environments/${env}"
done
cat <<NEXT

Then, in GitHub (Settings > Environments), which is better done by hand than by a script:
  * prod: add Required reviewers and restrict deployment branches to main.
  * release: restrict deployment tags to v*.
  * dev/test/prod: set the variables that cd.yml needs. The job summary of the 'Infrastructure'
    workflow lists them after an apply: AKS_RESOURCE_GROUP, AKS_CLUSTER_NAME, KEY_VAULT_NAME,
    WORKLOAD_IDENTITY_CLIENT_ID, INGRESS_HOST.

Terraform backend for local runs (infra/terraform/env/backend.hcl, git-ignored):
  resource_group_name  = "${STATE_RG}"
  storage_account_name = "${STATE_SA}"
  container_name       = "${STATE_CONTAINER}"
  key                  = "delivery-onboarding-agent.tfstate"
  use_azuread_auth     = true
NEXT
