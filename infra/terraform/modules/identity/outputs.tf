output "client_id" {
  description = "Client id of the application identity (annotation azure.workload.identity/client-id)."
  value       = azurerm_user_assigned_identity.app.client_id
}

output "principal_id" {
  description = "Object (principal) id of the application identity."
  value       = azurerm_user_assigned_identity.app.principal_id
}

output "id" {
  description = "Resource id of the application identity."
  value       = azurerm_user_assigned_identity.app.id
}
