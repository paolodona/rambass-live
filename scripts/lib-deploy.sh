# Shared by scripts/deploy.sh. Source it; do not run it.
#
# The server deploys a commit on origin/main, so: on main, clean and pushed. The gate (scripts/gate.sh)
# runs first, and exactly the tested commit is what ships.
#
# Where to deploy, first match wins:
#   DEPLOY_HOST and DEPLOY_USER
#   scripts/deploy.local (git-ignored, lines host=... and user=...)
#   1Password, item "whatevernote deploy" (the apps share one server)
# Unattended: a service account token in OP_SERVICE_ACCOUNT_TOKEN or ~/.config/whatevernote/op-token
# (the item is then read from the "Deploy" vault), and an SSH key at ~/.ssh/whatevernote_deploy
# (or DEPLOY_SSH_KEY).

die() { echo "$*" >&2; exit 1; }

# Sets skip_tests and preflight. Extra flags a project accepts go in gate_args.
parse_args() {
  skip_tests="" preflight="" gate_args=()
  local arg
  for arg in "$@"; do
    case $arg in
      --skip-tests) skip_tests=1 ;;
      preflight) preflight=1 ;;
      --quick) gate_args+=(--quick) ;;
      *) die "Usage: scripts/deploy.sh [preflight] [--skip-tests]" ;;
    esac
  done
}

# Arguments: git pathspecs to leave out of the "clean tree" check. Sets ref.
require_pushed_main() {
  [ "$(git rev-parse --abbrev-ref HEAD)" = main ] || die "Not on main: deploys only go from main."
  git fetch -q origin main || die "Cannot reach GitHub."
  [ -z "$(git status --porcelain -- . "$@")" ] || die "Uncommitted changes: commit and push first."
  [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] ||
    die "main and origin/main differ: git pull or git push first."
  ref=$(git rev-parse --short=12 HEAD)
}

run_gate() {
  if [ -n "$skip_tests" ]; then
    echo "=== Tests SKIPPED (--skip-tests) ==="
    return
  fi
  echo "=== Gate (scripts/gate.sh) ==="
  bash scripts/gate.sh ${gate_args[@]+"${gate_args[@]}"} || die "Gate failed: not deploying."
  git fetch -q origin main || die "Cannot reach GitHub."
  [ "$(git rev-parse --short=12 origin/main)" = "$ref" ] ||
    die "origin/main moved during the gate: git pull and run again."
}

load_target() {
  host=${DEPLOY_HOST:-} user=${DEPLOY_USER:-}
  if [ -n "$host" ] && [ -n "$user" ]; then return; fi
  if [ -f scripts/deploy.local ]; then
    host=$(sed -n 's/^[[:space:]]*host[[:space:]]*=[[:space:]]*\([^[:space:]]*\).*/\1/p' scripts/deploy.local)
    user=$(sed -n 's/^[[:space:]]*user[[:space:]]*=[[:space:]]*\([^[:space:]]*\).*/\1/p' scripts/deploy.local)
    [ -n "$host" ] && [ -n "$user" ] || die "scripts/deploy.local needs host=... and user=... lines"
    return
  fi
  command -v op >/dev/null || die "1Password CLI (op) not found. Install it, or set DEPLOY_HOST and DEPLOY_USER."
  local token_file="$HOME/.config/whatevernote/op-token" item
  if [ -z "${OP_SERVICE_ACCOUNT_TOKEN:-}" ] && [ -f "$token_file" ]; then
    OP_SERVICE_ACCOUNT_TOKEN=$(cat "$token_file")
    export OP_SERVICE_ACCOUNT_TOKEN
  fi
  if [ -n "${OP_SERVICE_ACCOUNT_TOKEN:-}" ]; then
    item=${DEPLOY_OP_ITEM:-op://Deploy/whatevernote deploy}
  else
    item=${DEPLOY_OP_ITEM:-op://Private/whatevernote deploy}
    export OP_ACCOUNT=${OP_ACCOUNT:-my.1password.com}
  fi
  host=$(op read "$item/host") || die "Could not read the host from 1Password ($item)."
  user=$(op read "$item/user") || die "Could not read the user from 1Password ($item)."
}

remote() {
  # BatchMode: fail at once instead of waiting for a password nobody can type.
  local opts=(-T -n -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=30 -o StrictHostKeyChecking=accept-new -o LogLevel=ERROR)
  local key=${DEPLOY_SSH_KEY:-$HOME/.ssh/whatevernote_deploy}
  if [ -f "$key" ]; then
    opts+=(-i "$key" -o IdentitiesOnly=yes -o IdentityAgent=none)
  elif [ -n "${DEPLOY_SSH_KEY:-}" ]; then
    die "DEPLOY_SSH_KEY does not exist: $key"
  fi
  ssh "${opts[@]}" "$user@$host" "$1"
}

# wait_until <seconds> <command...>: retries until the command succeeds.
wait_until() {
  local end=$((SECONDS + $1))
  shift
  until "$@"; do
    [ "$SECONDS" -lt "$end" ] || return 1
    sleep 5
  done
}

# For sites with /api/v1/health answering {"git_ref": ...}. Sets body.
health_has_ref() {
  body=$(curl -fsS -m 10 "$1" 2>/dev/null || true)
  echo "$body" | grep -Eq "\"git_ref\" *: *\"$ref\""
}
