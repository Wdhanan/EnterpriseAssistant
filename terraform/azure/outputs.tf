output "application_fqdn" {
  description = "HTTPS endpoint of the Container App."
  value       = azurerm_container_app.main.latest_revision_fqdn
}

output "application_url" {
  description = "Public HTTPS URL of the application."
  value       = "https://${azurerm_container_app.main.latest_revision_fqdn}"
}

output "postgres_fqdn" {
  description = "Private PostgreSQL endpoint."
  value       = azurerm_postgresql_flexible_server.postgres.fqdn
}

output "log_analytics_workspace_id" {
  description = "Log Analytics workspace ID for Azure Monitor."
  value       = azurerm_log_analytics_workspace.main.workspace_id
}

output "key_vault_name" {
  description = "Key Vault containing deployment secrets."
  value       = azurerm_key_vault.main.name
}
