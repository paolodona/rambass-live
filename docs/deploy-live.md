# Deploying live.rambass.com

The hosted site (docs/hosted.md) runs on the band's shared VPS, next to other sites:

- **Nginx Proxy Manager** owns ports 80 and 443 and the certificates. Cloudflare is in front.
- The site is one compose stack on the external Docker network `proxy`: container
  `live-prod-live-1`, port 8000, no published ports, at most 768 MB of memory.
- Everything is in the deploy user's home, because there is no passwordless `sudo`:
  `~/live-production` (a clone over https; the repo is public) and `~/live-backups`.
- The songs, the database and the Drive keys are in the Docker volume `live-prod_live_data`,
  mounted at `/data`. They are never in the image.

`<user>@<host>` below is the server. Its address is not in this repo, which is public.

## One-time setup

### 1. On this PC

Write `scripts/deploy.local` (git-ignored) with two lines, or leave it out and the scripts ask
1Password:

```
host=<host>
user=<user>
```

### 2. DNS

Cloudflare, zone `rambass.com`: an `A` record `live` with the server's address, **Proxied**.
SSL/TLS mode **Full**.

### 3. Google

Google Cloud console, one project:

1. **OAuth consent screen**: External. While it is in Testing, each band member has to be a test
   user, **and Drive has to be connected again every 7 days**: Google ends a testing app's offline
   access after a week. Publish it to stop that.
2. **Credentials, OAuth client ID**, type *Web application*, with these redirect URIs, exactly:
   - `https://live.rambass.com/api/v1/auth/google/callback`
   - `https://live.rambass.com/api/v1/drive/oauth/callback`
3. **Enable the Google Drive API** for the project.
4. The client id and secret go only into `.env` on the server (next step) and 1Password.

### 4. On the server

```bash
git clone https://github.com/paolodona/rambass-live.git ~/live-production
mkdir -p -m 700 ~/live-backups
cd ~/live-production
cp .env.deploy.example .env && chmod 600 .env
nano .env        # Google client id and secret, who may sign in, who is the admin
```

With no Google secret the site still runs; its sign-in page says "Sign-in is not set up yet".
Then, from the PC, `scripts/deploy-preflight.ps1` checks all of this and changes nothing.

### 5. First deploy

```powershell
scripts/deploy-production.ps1
```

The proxy host can only be saved with a working target once the container exists, so the very
first run may end with "got: no answer" even though the container is up. Go on with step 6.

### 6. Nginx Proxy Manager

Add Proxy Host:

- Domain `live.rambass.com`, scheme `http`, forward to `live-prod-live-1`, port `8000`
- Block common exploits on, **cache assets off**, websockets not needed
- SSL: request a Let's Encrypt certificate, Force SSL, HTTP/2
- Advanced:

  ```nginx
  client_max_body_size 100m;
  proxy_request_buffering off;
  proxy_read_timeout 300s;
  proxy_send_timeout 300s;
  ```

### 6b. A limit on signing in

Anybody can open the sign-in address, and each time the site writes a row. In Cloudflare, zone
`rambass.com`, **Security, WAF, Rate limiting rules**, add one rule:

- When: hostname equals `live.rambass.com` and URI path starts with `/api/v1/auth/`
- 20 requests in 10 seconds from the same IP: block for 10 seconds

### 7. Fill the site

A new site has no songs. Sign in as the admin, open
<https://live.rambass.com/tokens.html>, make a token, then on the PC:

```
rambass remote login          # asks for the token
rambass push --dry-run        # what would go
rambass push                  # song.yaml, lyrics, MIDI, setlists
rambass push --media          # the audio and video as well; this is several GB
```

From then on the site is the master copy of `songs/` and `setlists/`. `rambass pull` brings its
changes back to the PC, where they can be committed.

### 7b. The PC that does the heavy work

Splitting recordings, first drafts of the words and making videos happen on Paolo's PC, with the
same token: see [worker.md](worker.md). The site works without it; those jobs wait. Writing the
lyrics can also happen on the server itself, when it has 3 GB of memory free: the same page says how.

### 8. Nightly backup

```bash
bash ~/live-production/scripts/backup-db.sh        # once by hand
(crontab -l 2>/dev/null; echo '25 3 * * * bash ~/live-production/scripts/backup-db.sh >> ~/live-backups/backup.log 2>&1') | crontab -
```

`~/live-backups/live-YYYYMMDD.tar.gz` holds the database and every song file that is not audio,
video or a picture; the newest 14 are kept. **Not in it:** the audio and video (they are in Google
Drive and on the PC), earlier versions of files, and the Drive keys (connect Drive again). The
backups are on the same server, so copy one to the PC now and then:
`scp "<user>@<host>:live-backups/*.tar.gz" .`

## Deploy

```powershell
scripts/deploy-production.ps1              # gate, build, restart, wait for the new version
scripts/deploy-production.ps1 -GateOnly    # just the gate
scripts/deploy-production.ps1 -SkipTests   # when the gate already passed on this commit
```

It refuses uncommitted or unpushed code (edits under `songs/` and `setlists/` do not count: they
are not in the image). The gate runs ruff, every test in four parallel shards, and the web tests.

A deploy restarts the site: it is away for a few seconds, and an upload in progress goes on where
it was. The scripts never run `down -v`, `volume rm` or `system prune`, and neither should you:
the first two delete the songs, the last one clears the other sites' build caches.

The image carries `fonts-dejavu-core`, which the title cards are drawn in, and `reaper/scripts/`, which
goes into the zip of the show. After the first deploy with them, make one title card and download the
show once.

Downloading the show is one long answer, as long as all the backing tracks and videos together. It
is sent as it is read, so it needs hardly any memory, and it tells the proxy not to collect it first.

## Deploy from anywhere (GitHub Actions)

A push to `main` runs ruff and every test, then waits. A required reviewer approves it on GitHub
(website or mobile app), and Actions tells the VPS over SSH to deploy that commit. `.github/workflows/deploy.yml` is the
workflow, `scripts/vps-deploy.sh` the script on the VPS. A push that only touches docs, songs,
setlists or the player does not start it; **Actions -> Deploy -> Run workflow** always does. The PC
script still works.

**Why it is safe on a public repo**

- Only people with write access can push to `main` or start the workflow. It never runs for a pull
  request, and GitHub gives a pull request from a fork no secrets.
- The SSH key lives in the `production` environment: only `main`, and only after a required reviewer
  approves. A reviewer needs no access to the server.
- On the VPS that key can run one command, `live-deploy <commit>`: no shell, no port forwarding.
  It deploys only a commit that is on `main` and not older than the running one. So a leaked key
  could redeploy `main` and nothing else.
- **Who can push to `main` effectively controls the server**: the deploy runs that commit's compose
  file with Docker, which can reach the whole machine. Keep two-factor sign-in on for GitHub. The
  approval stops accidents and strangers; it does not protect against someone signed in as a
  developer. A developer with write access who can also approve has that control without any SSH
  key.
- Actions logs are public, so the build's output stays on the VPS, in `~/live-deploy.log`.

### Set it up (once)

On the VPS, signed in as the deploy user, install the script and make a key only for this (no
`sudo` needed):

```bash
cd ~/live-production && git pull --ff-only
install -D -m 555 scripts/vps-deploy.sh ~/.local/bin/live-deploy
ssh-keygen -t ed25519 -N '' -C live-actions -f ~/live_actions
printf '\nrestrict,command="%s/.local/bin/live-deploy" %s\n' "$HOME" "$(cat ~/live_actions.pub)" >> ~/.ssh/authorized_keys
ssh -i ~/live_actions -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new localhost bash
```

The last line checks the lock: it must answer `live-deploy: expected a full commit id`, and not
open a shell. SSH must accept connections from anywhere, because GitHub's machines have no fixed
address.

On GitHub, **Settings -> Environments -> New environment** `production`: required reviewers, every
developer who may release (they must have accepted their invitation to the repository first, or
GitHub leaves them off without saying so), "Prevent self-review" off, administrators may not
bypass, deployment branches `main` only. Its **environment secrets**:

| Name | Value |
|---|---|
| `DEPLOY_SSH_KEY` | `cat ~/live_actions`, BEGIN and END lines included |
| `DEPLOY_HOST` | the VPS address |
| `DEPLOY_USER` | the deploy user |
| `DEPLOY_KNOWN_HOSTS` | the VPS address, a space, then `cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub` |

Then the repository variable `DEPLOY_ENABLED` = `true` (until then the workflow only tests), run
the workflow once, approve it, and `rm ~/live_actions ~/live_actions.pub`.

To switch it off, delete the line from `~/.ssh/authorized_keys`. A later change to
`scripts/vps-deploy.sh` does nothing until the `install` line is run again, on purpose.

## Day to day, on the server

```bash
cd ~/live-production
docker compose -f docker-compose.deploy.yml ps
docker compose -f docker-compose.deploy.yml logs --tail 100 -f
docker compose -f docker-compose.deploy.yml up -d        # after a change to .env
```

`https://live.rambass.com/api/v1/health` says which version runs and what is wrong, if anything.
Somebody leaves the band: take the address out of `LIVE_ALLOWED_EMAILS`, then `up -d`.

## Go back to an earlier version

```bash
cd ~/live-production
git checkout <older commit>
export GIT_REF=$(git rev-parse --short=12 HEAD)
docker compose -f docker-compose.deploy.yml build
docker compose -f docker-compose.deploy.yml up -d
```

Run `git checkout main` there before the next scripted deploy. If the newer version changed the
database, the older one does not start on it: fix forward instead.

## Restore a backup

This replaces the database and the song files by those of the backup. The current ones are moved
to `/data/before-restore-<time>` inside the volume, not deleted. The site has to be stopped. A
backup that is damaged is refused before anything moves.

```bash
cd ~/live-production
compose="docker compose -f docker-compose.deploy.yml"
$compose stop live
gunzip -c ~/live-backups/live-YYYYMMDD.tar.gz \
  | $compose run --rm -T --no-deps --entrypoint python live -m rambass.hosted.restore
$compose start live
```

Read what it prints before the last line: it says "Restored", or "Nothing was restored" and why.
Files that did not exist at the time of the backup stay where they are, audio included.

**Then open the Drive page.** Drive still holds the newer versions, and the site no longer trusts
what the two agreed on. Files that are equal pair up by themselves; each one that differs is
listed as changed on both sides, and nothing is copied until somebody chooses. After undoing a
bad edit that is "Use the one from the site".
