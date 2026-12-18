data "azurerm_client_config" "current" {}

locals {
  tags = {
    Project     = "EnterpriseAssistant"
    Environment = "demo"
    ManagedBy   = "Terraform"
  }
  postgres_database = "knowledge"
  postgres_user     = "knowledgeadmin"
  postgres_host     = azurerm_postgresql_flexible_server.postgres.fqdn
  database_url      = "postgresql+psycopg://${local.postgres_user}:${urlencode(random_password.postgres.result)}@${local.postgres_host}:5432/${local.postgres_database}?sslmode=require"
}

resource "random_password" "postgres" {
  length           = 32
  special          = true
  override_special = "-_=."
}

resource "azurerm_resource_group" "main" {
  name     = var.resource_group_name
  location = var.location
  tags     = local.tags
}

resource "azurerm_log_analytics_workspace" "main" {
  name                = "${var.project_name}-logs"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
  tags                = local.tags
}

resource "azurerm_virtual_network" "main" {
  name                = "${var.project_name}-vnet"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  address_space       = ["10.40.0.0/16"]
  tags                = local.tags
}

resource "azurerm_subnet" "container_apps" {
  name                 = "container-apps"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = ["10.40.0.0/23"]

  delegation {
    name = "container-apps-delegation"

    service_delegation {
      name = "Microsoft.App/environments"
      actions = [
        "Microsoft.Network/virtualNetworks/subnets/join/action",
      ]
    }
  }
}

resource "azurerm_subnet" "postgres" {
  name                 = "postgres"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = ["10.40.2.0/24"]

  delegation {
    name = "postgresql-delegation"

    service_delegation {
      name = "Microsoft.DBforPostgreSQL/flexibleServers"
      actions = [
        "Microsoft.Network/virtualNetworks/subnets/join/action",
      ]
    }
  }
}

resource "azurerm_private_dns_zone" "postgres" {
  name                = "privatelink.postgres.database.azure.com"
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "postgres" {
  name                  = "postgres-vnet-link"
  resource_group_name   = azurerm_resource_group.main.name
  private_dns_zone_name = azurerm_private_dns_zone.postgres.name
  virtual_network_id    = azurerm_virtual_network.main.id
  registration_enabled  = false
}

resource "azurerm_postgresql_flexible_server" "postgres" {
  name                          = "${var.project_name}-pg-${substr(md5(azurerm_resource_group.main.id), 0, 6)}"
  resource_group_name           = azurerm_resource_group.main.name
  location                      = azurerm_resource_group.main.location
  version                       = "16"
  administrator_login           = local.postgres_user
  administrator_password        = random_password.postgres.result
  delegated_subnet_id           = azurerm_subnet.postgres.id
  private_dns_zone_id           = azurerm_private_dns_zone.postgres.id
  public_network_access_enabled = false
  sku_name                      = var.postgres_sku
  storage_mb                    = var.postgres_storage_mb
  backup_retention_days         = 7
  zone                          = "1"
  tags                          = local.tags

  depends_on = [azurerm_private_dns_zone_virtual_network_link.postgres]
}

resource "azurerm_postgresql_flexible_server_database" "knowledge" {
  name      = local.postgres_database
  server_id = azurerm_postgresql_flexible_server.postgres.id
  charset   = "UTF8"
  collation = "en_US.utf8"
}

resource "azurerm_postgresql_flexible_server_configuration" "extensions" {
  name      = "azure.extensions"
  server_id = azurerm_postgresql_flexible_server.postgres.id
  value     = "VECTOR"
}

resource "azurerm_storage_account" "main" {
  name                            = "${var.project_name}${substr(md5(azurerm_resource_group.main.id), 0, 6)}"
  resource_group_name             = azurerm_resource_group.main.name
  location                        = azurerm_resource_group.main.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  https_traffic_only_enabled      = true
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  tags                            = local.tags
}

resource "azurerm_storage_share" "documents" {
  name               = "documents"
  storage_account_id = azurerm_storage_account.main.id
  quota              = 10
}

resource "azurerm_storage_share" "embedding_cache" {
  name               = "embedding-cache"
  storage_account_id = azurerm_storage_account.main.id
  quota              = 5
}

resource "azurerm_container_app_environment" "main" {
  name                           = "${var.project_name}-cae"
  location                       = azurerm_resource_group.main.location
  resource_group_name            = azurerm_resource_group.main.name
  infrastructure_subnet_id       = azurerm_subnet.container_apps.id
  internal_load_balancer_enabled = false
  log_analytics_workspace_id     = azurerm_log_analytics_workspace.main.id
  tags                           = local.tags
}

resource "azurerm_container_app_environment_storage" "documents" {
  name                         = "documents"
  container_app_environment_id = azurerm_container_app_environment.main.id
  account_name                 = azurerm_storage_account.main.name
  access_key                   = azurerm_storage_account.main.primary_access_key
  share_name                   = azurerm_storage_share.documents.name
  access_mode                  = "ReadWrite"
}

resource "azurerm_container_app_environment_storage" "embedding_cache" {
  name                         = "embedding-cache"
  container_app_environment_id = azurerm_container_app_environment.main.id
  account_name                 = azurerm_storage_account.main.name
  access_key                   = azurerm_storage_account.main.primary_access_key
  share_name                   = azurerm_storage_share.embedding_cache.name
  access_mode                  = "ReadWrite"
}

resource "azurerm_key_vault" "main" {
  name                          = "${var.project_name}-${substr(md5(azurerm_resource_group.main.id), 0, 6)}"
  location                      = azurerm_resource_group.main.location
  resource_group_name           = azurerm_resource_group.main.name
  tenant_id                     = data.azurerm_client_config.current.tenant_id
  sku_name                      = "standard"
  purge_protection_enabled      = false
  soft_delete_retention_days    = 7
  rbac_authorization_enabled    = true
  public_network_access_enabled = true
  tags                          = local.tags
}

resource "azurerm_role_assignment" "terraform_key_vault_secrets" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_key_vault_secret" "postgres_password" {
  name         = "postgres-password"
  value        = random_password.postgres.result
  key_vault_id = azurerm_key_vault.main.id
  depends_on   = [azurerm_role_assignment.terraform_key_vault_secrets]
}

resource "azurerm_key_vault_secret" "llm_api_key" {
  name         = "llm-api-key"
  value        = var.llm_api_key
  key_vault_id = azurerm_key_vault.main.id
  depends_on   = [azurerm_role_assignment.terraform_key_vault_secrets]
}

resource "azurerm_key_vault_secret" "app_auth_password" {
  name         = "app-auth-password"
  value        = var.app_auth_password
  key_vault_id = azurerm_key_vault.main.id
  depends_on   = [azurerm_role_assignment.terraform_key_vault_secrets]
}

resource "azurerm_container_app" "main" {
  name                         = "${var.project_name}-app"
  resource_group_name          = azurerm_resource_group.main.name
  container_app_environment_id = azurerm_container_app_environment.main.id
  revision_mode                = "Single"
  tags                         = local.tags

  identity {
    type = "SystemAssigned"
  }

  secret {
    name  = "database-url"
    value = local.database_url
  }

  secret {
    name  = "llm-api-key"
    value = var.llm_api_key
  }

  secret {
    name  = "app-auth-password"
    value = var.app_auth_password
  }

  dynamic "secret" {
    for_each = var.ghcr_username != "" && var.ghcr_password != "" ? [1] : []
    content {
      name  = "ghcr-password"
      value = var.ghcr_password
    }
  }

  dynamic "registry" {
    for_each = var.ghcr_username != "" && var.ghcr_password != "" ? [1] : []
    content {
      server               = "ghcr.io"
      username             = var.ghcr_username
      password_secret_name = "ghcr-password"
    }
  }

  ingress {
    external_enabled           = true
    target_port                = 8000
    transport                  = "http"
    allow_insecure_connections = false

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }

    dynamic "ip_security_restriction" {
      for_each = var.allowed_public_cidrs
      content {
        name             = "allowed-${ip_security_restriction.key}"
        ip_address_range = ip_security_restriction.value
        action           = "Allow"
      }
    }
  }

  template {
    min_replicas = 1
    max_replicas = 2

    container {
      name   = "api"
      image  = var.container_image
      cpu    = 1.0
      memory = "2Gi"

      env {
        name        = "DATABASE_URL"
        secret_name = "database-url"
      }
      env {
        name        = "LLM_API_KEY"
        secret_name = "llm-api-key"
      }
      env {
        name  = "LLM_BASE_URL"
        value = var.llm_base_url
      }
      env {
        name  = "LLM_MODEL"
        value = var.llm_model
      }
      env {
        name  = "DOCUMENT_STORAGE_DIR"
        value = "/var/lib/knowledge-ai/documents"
      }
      env {
        name  = "FASTEMBED_CACHE_DIR"
        value = "/var/cache/fastembed"
      }
      env {
        name  = "APP_AUTH_USERNAME"
        value = var.app_auth_username
      }
      env {
        name        = "APP_AUTH_PASSWORD"
        secret_name = "app-auth-password"
      }

      volume_mounts {
        name = "documents"
        path = "/var/lib/knowledge-ai/documents"
      }
      volume_mounts {
        name = "embedding-cache"
        path = "/var/cache/fastembed"
      }

      startup_probe {
        transport = "HTTP"
        port      = 8000
        path      = "/health"

        interval_seconds        = 10
        timeout                 = 5
        failure_count_threshold = 30
      }

      readiness_probe {
        transport = "HTTP"
        port      = 8000
        path      = "/health"

        interval_seconds        = 10
        timeout                 = 5
        failure_count_threshold = 3
      }

      liveness_probe {
        transport = "HTTP"
        port      = 8000
        path      = "/health"

        interval_seconds        = 30
        timeout                 = 5
        failure_count_threshold = 3
      }
    }

    volume {
      name         = "documents"
      storage_name = azurerm_container_app_environment_storage.documents.name
      storage_type = "AzureFile"
    }

    volume {
      name         = "embedding-cache"
      storage_name = azurerm_container_app_environment_storage.embedding_cache.name
      storage_type = "AzureFile"
    }
  }

  depends_on = [
    azurerm_postgresql_flexible_server_database.knowledge,
    azurerm_postgresql_flexible_server_configuration.extensions,
  ]
}
