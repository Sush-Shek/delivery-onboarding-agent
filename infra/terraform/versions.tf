terraform {
  required_version = ">= 1.9"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = ">= 4.70, < 5.17"
    }
    time = {
      source  = "hashicorp/time"
      version = ">= 0.12"
    }
  }

  # Partial backend configuration: the storage account is not hard-coded. Supply it at init time:
  #   terraform init -backend-config=env/backend.hcl
  # (copy env/backend.hcl.example). Use one workspace per environment (dev, test, prod); the
  # azurerm backend stores each workspace in its own blob under the same key.
  backend "azurerm" {}
}
