provider "azurerm" {
  # azurerm 4.x requires a subscription id. Null falls back to the ARM_SUBSCRIPTION_ID
  # environment variable, which the CD pipeline sets (OIDC: ARM_USE_OIDC, ARM_CLIENT_ID,
  # ARM_TENANT_ID, ARM_SUBSCRIPTION_ID). No credentials are ever written to files.
  subscription_id = var.subscription_id

  features {
    key_vault {
      # Never purge on destroy (purge protection is on); recover a soft-deleted vault of the
      # same name instead of failing when an environment is rebuilt.
      purge_soft_delete_on_destroy    = false
      recover_soft_deleted_key_vaults = true
    }

    resource_group {
      # Refuse to delete a resource group that contains resources Terraform does not know about.
      prevent_deletion_if_contains_resources = true
    }
  }
}
