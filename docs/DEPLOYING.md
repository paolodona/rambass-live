# Deploying live.rambass.com

This page is the authority on how to deploy. Pushing to `main` deploys nothing and runs no deploy tests. A deploy happens only when someone starts one.

| From | Command | Skip the tests |
|---|---|---|
| Linux or macOS (**default**) | `scripts/deploy.sh` | `--skip-tests` |
| Windows | `scripts/deploy-production.ps1` | `-SkipTests` |
| GitHub (by hand, when no machine is set up) | Actions -> Deploy -> Run workflow, on `main` | not possible |

1. Commit and push to `main`. The server builds from `origin/main`, and the scripts refuse a dirty tree, another branch or a `main` that differs from `origin/main`.
2. Check access, changing nothing: `scripts/deploy.sh preflight   # Windows: scripts/deploy-preflight.ps1`
3. Deploy with the command above.

## Tests

`scripts/gate.sh` holds every check, and every route above runs it before deploying: ruff, pytest (four parallel shards) and the web tests.
A failing check or a missing tool stops the deploy. Add new checks to `gate.sh`, not to the deploy scripts or the workflow.

This machine needs: `uv`, `node`, `ffmpeg`. On Windows the gate runs through Git Bash.

## Access

The deploy scripts find the server in this order: `DEPLOY_HOST` and `DEPLOY_USER`; on Linux/macOS (and in most PowerShell scripts) a git-ignored `scripts/deploy.local` with `host=` and `user=` lines; 1Password, item `whatevernote deploy`.

To deploy without anyone unlocking 1Password (a Claude session, say), the machine needs:
- a 1Password service account token in `~/.config/whatevernote/op-token` (chmod 600) or `OP_SERVICE_ACCOUNT_TOKEN`; the item is then read from the `Deploy` vault;
- an SSH key the server accepts at `~/.ssh/whatevernote_deploy` (or `DEPLOY_SSH_KEY`).

The server and these credentials are shared by several apps, so the key can reach all of them.

## From GitHub

You need write access to the repository. Actions -> Deploy -> Run workflow, branch `main`. It runs `scripts/gate.sh`, and only if that passes tells the server to deploy the commit and checks that live.rambass.com reports it. No approval step.
The workflow uses its own restricted key, which can only deploy a commit on `main`. The key and its server script are described in the setup guide.

## Notes for this project

A deploy never touches the songs. The gate takes several minutes.
