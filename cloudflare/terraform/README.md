# Terraform deployment for the workbench

`main.tf` manages the Worker, Worker Version and deployment with the Cloudflare
Terraform provider `~> 5.30.0`. `deploy.sh` covers the two pieces the provider
does not expose yet:

- The container image. Terraform has no image upload resource, so the script
  builds `cloudflare/Dockerfile` with Docker, pushes the image to the Cloudflare
  managed registry through `wrangler containers push`, and passes the resulting
  digest to Terraform.
- The Durable Object managed container application. Provider 5.30 has no
  `cloudflare_container_application` resource (a pull request was closed without
  merge), so the script registers the application through
  `POST /accounts/{account_id}/containers/applications` after the Terraform
  deployment creates the namespace.

## Usage

```bash
export CLOUDFLARE_ACCOUNT_ID=...
export CLOUDFLARE_API_TOKEN=...
./cloudflare/terraform/deploy.sh
```

The script deploys a separate Worker named `document-retrieval-ops-workbench-tf`
by default; pass `WORKER_NAME=...` to change it. Set `IMAGE=registry.cloudflare.com/...@sha256:...`
to skip the Docker build and push and reuse an existing registry image.

State (`terraform.tfstate`, `.terraform/`, `bundle/`) is local and gitignored.
To remove the Terraform-managed Worker:

```bash
terraform -chdir=cloudflare/terraform destroy \
  -var account_id="$CLOUDFLARE_ACCOUNT_ID" \
  -var image="$IMAGE"
```

Then delete the container application whose id equals the Durable Object
namespace id with `npx wrangler containers delete <id>` (run from `cloudflare/`).

## Notes on the provider limits

- The Workers Versions API rejects a `durable_object_namespace` binding that
  points at a class created in the same version. The version therefore declares
  the class through `exports` and the Worker code reaches it via
  `ctx.exports.WorkbenchContainer`.
- `cloudflare_worker_version` only carries `containers = [{ class_name = ... }]`;
  it cannot attach named images to a Durable Object managed container. The
  script passes the digest as the `WORKBENCH_IMAGE` plain-text binding instead,
  and `src/index.ts` falls back to it when `ctx.container.images.base` is absent.
- Each version is immutable, so Terraform replaces the version and deployment
  when the bundle, bindings or image digest change.
