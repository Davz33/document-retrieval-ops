#!/usr/bin/env bash
# Build, push and deploy the workbench Worker and container through Terraform.
#
# Required env:
#   CLOUDFLARE_ACCOUNT_ID
#   CLOUDFLARE_API_TOKEN   (Workers Scripts Write, Workers Containers Write, account read)
#
# Optional env:
#   WORKER_NAME            default <repo>-workbench-tf
#   IMAGE                  digest-pinned registry image; skips docker build and push
#   BUNDLE_DIR             default cloudflare/terraform/bundle

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TF_DIR="$ROOT/cloudflare/terraform"
BUNDLE_DIR="${BUNDLE_DIR:-$TF_DIR/bundle}"
REPO_NAME="$(basename "$ROOT")"
WORKER_NAME="${WORKER_NAME:-${REPO_NAME}-workbench-tf}"

: "${CLOUDFLARE_ACCOUNT_ID:?set CLOUDFLARE_ACCOUNT_ID}"
: "${CLOUDFLARE_API_TOKEN:?set CLOUDFLARE_API_TOKEN}"

api() {
  local method="$1" path="$2" body="${3:-}"
  if [ -n "$body" ]; then
    curl -sS -X "$method" \
      -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" \
      -H "Content-Type: application/json" \
      -d "$body" "https://api.cloudflare.com/client/v4$path"
  else
    curl -sS -X "$method" \
      -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" \
      "https://api.cloudflare.com/client/v4$path"
  fi
}

if [ -z "${IMAGE:-}" ]; then
  TAG="${WORKER_NAME}:$(date +%Y%m%d%H%M%S)"
  echo "Building image $TAG"
  docker build --platform linux/amd64 -f "$ROOT/cloudflare/Dockerfile" -t "$TAG" "$ROOT"
  echo "Pushing $TAG to the Cloudflare managed registry"
  (cd "$ROOT/cloudflare" && npx wrangler containers push "$TAG")
  IMAGE="$(docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$TAG" \
    | grep '^registry.cloudflare.com/' | head -1 || true)"
  if [ -z "$IMAGE" ]; then
    echo "No registry.cloudflare.com digest found for $TAG" >&2
    exit 1
  fi
fi

# An image pushed straight to the registry is not runnable until Cloudflare
# prepares its snapshot artifacts. This call is idempotent and returns 200 when
# the image is ready.
echo "Preparing image $IMAGE"
for _ in $(seq 1 150); do
  PREP="$(api POST "/accounts/$CLOUDFLARE_ACCOUNT_ID/containers/image-preparations" "$(jq -n --arg image "$IMAGE" '{image: $image}')")"
  PREP_STATUS="$(echo "$PREP" | jq -r '.result.status // empty')"
  if [ "$PREP_STATUS" = "ready" ]; then
    break
  fi
  if [ "$PREP_STATUS" = "error" ]; then
    echo "Image preparation failed: $PREP" >&2
    exit 1
  fi
  sleep 4
done
if [ "${PREP_STATUS:-}" != "ready" ]; then
  echo "Image preparation did not finish: $PREP" >&2
  exit 1
fi

echo "Bundling Worker modules"
(cd "$ROOT/cloudflare" && npx wrangler deploy --dry-run --outdir "$BUNDLE_DIR")

SUBDOMAIN="$(api GET "/accounts/$CLOUDFLARE_ACCOUNT_ID/workers/subdomain" | jq -r '.result.subdomain')"
if [ -z "$SUBDOMAIN" ] || [ "$SUBDOMAIN" = "null" ]; then
  echo "Could not read the workers.dev subdomain" >&2
  exit 1
fi
PUBLIC_HOST="${WORKER_NAME}.${SUBDOMAIN}.workers.dev"

terraform -chdir="$TF_DIR" init -input=false
terraform -chdir="$TF_DIR" apply -input=false -auto-approve \
  -var "account_id=$CLOUDFLARE_ACCOUNT_ID" \
  -var "worker_name=$WORKER_NAME" \
  -var "image=$IMAGE" \
  -var "public_host=$PUBLIC_HOST"

# Provider 5.30 cannot create the Durable Object managed container
# application. Find the namespace created by the deployment and register it.
NAMESPACE_ID=""
for _ in 1 2 3 4 5 6 7 8 9 10; do
  NAMESPACE_ID="$(api GET "/accounts/$CLOUDFLARE_ACCOUNT_ID/workers/durable_objects/namespaces" \
    | jq -r --arg script "$WORKER_NAME" \
      '.result[] | select(.script == $script and .class == "WorkbenchContainer") | .id' \
    | head -1)"
  [ -n "$NAMESPACE_ID" ] && break
  sleep 2
done
if [ -z "$NAMESPACE_ID" ]; then
  echo "Durable Object namespace for $WORKER_NAME was not found" >&2
  exit 1
fi

APP_URL="/accounts/$CLOUDFLARE_ACCOUNT_ID/containers/applications/$NAMESPACE_ID"
APP_STATUS="$(curl -sS -o /dev/null -w '%{http_code}' \
  -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" \
  "https://api.cloudflare.com/client/v4$APP_URL")"
if [ "$APP_STATUS" = "200" ]; then
  echo "Container application $NAMESPACE_ID already registered"
elif [ "$APP_STATUS" = "404" ]; then
  APP_BODY="$(jq -n --arg name "${WORKER_NAME}-workbenchcontainer" --arg ns "$NAMESPACE_ID" \
    '{name: $name, scheduling_policy: "durable_object", durable_objects: {namespace_id: $ns}}')"
  CREATED="$(api POST "/accounts/$CLOUDFLARE_ACCOUNT_ID/containers/applications" "$APP_BODY")"
  if ! echo "$CREATED" | jq -e '.success == true' >/dev/null; then
    echo "Could not create container application: $CREATED" >&2
    exit 1
  fi
  echo "Registered container application ${WORKER_NAME}-workbenchcontainer"
else
  echo "Unexpected response $APP_STATUS for $APP_URL" >&2
  exit 1
fi

echo "Worker URL: https://$PUBLIC_HOST"
echo "Probe:      curl https://$PUBLIC_HOST/_health"
