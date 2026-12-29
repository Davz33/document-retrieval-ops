variable "account_id" {
  type        = string
  description = "Cloudflare account id that owns the Worker and the container registry."
}

variable "worker_name" {
  type        = string
  description = "Worker name for this Terraform-managed copy."
  default     = "document-retrieval-ops-workbench-tf"
}

variable "image" {
  type        = string
  description = "Digest-pinned image reference in the Cloudflare managed registry."
}

variable "public_host" {
  type        = string
  description = "workers.dev hostname passed to Shiny for WebSocket origin checks."
  default     = "document-retrieval-ops-workbench-tf.workbench-demos.workers.dev"
}
