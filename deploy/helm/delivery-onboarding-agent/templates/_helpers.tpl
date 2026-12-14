{{/*
Chart name, truncated to the 63 character DNS label limit.
*/}}
{{- define "doa.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Fully qualified resource name. If the release name already contains the chart name it is used as-is.
*/}}
{{- define "doa.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Namespace. The federated identity credential created by Terraform is bound to the namespace and
service account name, so the chart pins the namespace through values.namespaceOverride and falls
back to the release namespace only when that is empty.
*/}}
{{- define "doa.namespace" -}}
{{- default .Release.Namespace .Values.namespaceOverride }}
{{- end }}

{{/*
Chart label value.
*/}}
{{- define "doa.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Image tag: explicit values.image.tag, else the chart appVersion.
*/}}
{{- define "doa.imageTag" -}}
{{- default .Chart.AppVersion .Values.image.tag }}
{{- end }}

{{/*
Image reference. A digest, when set, takes precedence over the tag (immutable pin).
*/}}
{{- define "doa.image" -}}
{{- if .Values.image.digest -}}
{{- printf "%s@%s" .Values.image.repository .Values.image.digest -}}
{{- else -}}
{{- printf "%s:%s" .Values.image.repository (include "doa.imageTag" .) -}}
{{- end -}}
{{- end }}

{{/*
Selector labels. Immutable once the Deployment exists, so keep them minimal.
*/}}
{{- define "doa.selectorLabels" -}}
app.kubernetes.io/name: {{ include "doa.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
Common labels.
*/}}
{{- define "doa.labels" -}}
helm.sh/chart: {{ include "doa.chart" . }}
{{ include "doa.selectorLabels" . }}
app.kubernetes.io/version: {{ include "doa.imageTag" . | trunc 63 | trimSuffix "-" | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: delivery-onboarding-agent
{{- with .Values.commonLabels }}
{{ toYaml . }}
{{- end }}
{{- end }}

{{/*
Service account name. Defaults to the fullname; the Azure federated credential expects
"delivery-onboarding-agent", which is what values.yaml sets explicitly.
*/}}
{{- define "doa.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "doa.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/*
Name of the Kubernetes Secret that the Secrets Store CSI driver syncs from Key Vault.
*/}}
{{- define "doa.secretName" -}}
{{- printf "%s-secrets" (include "doa.fullname" .) | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
OTLP endpoint handed to the application.
  sidecar  -> collector container in the same pod (loopback, no network policy needed)
  external -> values.otel.endpoint (a cluster collector)
  none     -> empty (application falls back to its own default: console in dev, off elsewhere)
*/}}
{{- define "doa.otelEndpoint" -}}
{{- if eq .Values.otel.mode "sidecar" -}}
http://127.0.0.1:4318
{{- else if eq .Values.otel.mode "external" -}}
{{ required "otel.endpoint is required when otel.mode=external" .Values.otel.endpoint }}
{{- end -}}
{{- end }}

{{/*
Pod labels shared by the app pods (also used for the workload identity webhook).
*/}}
{{- define "doa.podLabels" -}}
{{ include "doa.labels" . }}
azure.workload.identity/use: "true"
{{- with .Values.podLabels }}
{{ toYaml . }}
{{- end }}
{{- end }}
