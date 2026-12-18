variable "subscription_id" {
  description = "Azure subscription ID containing the deployment."
  type        = string
}

variable "location" {
  description = "Azure region for all resources."
  type        = string
  default     = "North Europe"
}

variable "resource_group_name" {
  description = "Resource group name."
  type        = string
  default     = "rg-enterprise-assistant-northeurope"
}

variable "project_name" {
  description = "Short lowercase name used in Azure resource names."
  type        = string
  default     = "enterpriseai"

  validation {
    condition     = can(regex("^[a-z0-9]{3,18}$", var.project_name))
    error_message = "project_name must contain 3-18 lowercase letters or digits."
  }
}

variable "container_image" {
  description = "Full container image reference, for example ghcr.io/wdhanan/enterpriseassistant:sha-<commit>."
  type        = string
  default     = "ghcr.io/wdhanan/enterpriseassistant:latest"
}

variable "ghcr_username" {
  description = "GitHub username used to pull a private GHCR image; leave empty for public images."
  type        = string
  default     = ""
}

variable "ghcr_password" {
  description = "GitHub PAT with read:packages used to pull a private GHCR image."
  type        = string
  sensitive   = true
  default     = ""
}

variable "llm_api_key" {
  description = "OpenRouter or OpenAI-compatible API key."
  type        = string
  sensitive   = true
  default     = ""
}

variable "llm_base_url" {
  description = "OpenAI-compatible base URL."
  type        = string
  default     = "https://openrouter.ai/api/v1"
}

variable "llm_model" {
  description = "LLM model identifier."
  type        = string
  default     = "openai/gpt-4o-mini"
}

variable "app_auth_username" {
  description = "Username for optional HTTP Basic authentication."
  type        = string
  default     = "demo"
}

variable "app_auth_password" {
  description = "Password for optional HTTP Basic authentication."
  type        = string
  sensitive   = true
}

variable "postgres_sku" {
  description = "Azure PostgreSQL Flexible Server burstable SKU."
  type        = string
  default     = "B_Standard_B1ms"
}

variable "postgres_storage_mb" {
  description = "PostgreSQL storage in MB."
  type        = number
  default     = 32768

  validation {
    condition     = var.postgres_storage_mb >= 32768
    error_message = "Use at least 32 GB (32768 MB) of PostgreSQL storage."
  }
}

variable "allowed_public_cidrs" {
  description = "Optional CIDRs allowed through public Container Apps ingress; leave empty to allow the public internet."
  type        = list(string)
  default     = []
}
