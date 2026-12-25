terraform {
  required_version = ">= 1.5.0"
  required_providers {
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = "~> 5.30.0"
    }
  }
}

provider "cloudflare" {}

# Worker, version and deployment for the Shiny workbench. The container image
# and its Durable Object managed application are handled outside Terraform:
# provider 5.30 has no resource for either. See README.md.

resource "cloudflare_worker" "workbench" {
  account_id = var.account_id
  name       = var.worker_name

  observability = {
    enabled = true
  }

  subdomain = {
    enabled          = true
    previews_enabled = false
  }
}

resource "cloudflare_worker_version" "workbench" {
  account_id          = var.account_id
  worker_id           = cloudflare_worker.workbench.id
  compatibility_date  = "2026-12-17"
  compatibility_flags = ["nodejs_compat"]
  main_module         = "index.js"

  modules = [{
    name         = "index.js"
    content_file = "${path.module}/bundle/index.js"
    content_type = "application/javascript+module"
  }]

  # The Workers Versions API rejects a durable_object_namespace binding to a
  # class created by the same version, so the Worker reaches the Durable Object
  # through ctx.exports and the image reference arrives as a binding.
  bindings = [
    {
      type = "plain_text"
      name = "WORKBENCH_IMAGE"
      text = var.image
    },
    {
      type = "plain_text"
      name = "PUBLIC_HOST"
      text = var.public_host
    },
  ]

  exports = {
    WorkbenchContainer = {
      type    = "durable-object"
      storage = "sqlite"
      state   = "created"
    }
  }

  containers = [{ class_name = "WorkbenchContainer" }]
}

resource "cloudflare_workers_deployment" "workbench" {
  account_id  = var.account_id
  script_name = cloudflare_worker.workbench.name
  strategy    = "percentage"

  versions = [{
    percentage = 100
    version_id = cloudflare_worker_version.workbench.id
  }]
}
