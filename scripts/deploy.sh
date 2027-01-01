#!/usr/bin/env bash
# Deploy https://live.rambass.com from Linux or macOS (docs/deploy-live.md).
# Usage: scripts/deploy.sh [preflight] [--skip-tests]
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/lib-deploy.sh
parse_args "$@"
url=https://live.rambass.com/api/v1/health
compose="docker compose -f docker-compose.deploy.yml"
# The clone is in the deploy user's home.
enter='cd ~/live-production'

if [ -n "$preflight" ]; then
  load_target
  remote "$enter && test -f .env && docker network inspect proxy >/dev/null && echo Server ready" || die "Pre-flight failed."
  exit 0
fi

# songs/ and setlists/ never enter the image, so edits there cannot change what is deployed.
require_pushed_main ':(exclude)songs' ':(exclude)setlists'
run_gate
load_target
echo "=== Deploying $ref to live.rambass.com ==="
remote "set -e; $enter; git fetch -q origin main; git merge -q --ff-only $ref; test \$(git rev-parse --short=12 HEAD) = $ref; export GIT_REF=$ref; $compose build; $compose up -d; docker image prune -f"
echo "Waiting for $url to report $ref..."
wait_until 240 health_has_ref "$url" || die "Expected $ref, got: ${body:-no answer}"
echo "$body" | grep -Eq '"ok" *: *true' || die "Deployed $ref, but the site is not healthy: $body"
echo "Deployed $ref to live.rambass.com."
