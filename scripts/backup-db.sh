#!/usr/bin/env bash
# Nightly backup of live.rambass.com on the VPS (docs/deploy-live.md): the database and every
# song file that is not audio, video or a picture. Written by the host user, no bind mount.
# Keeps the newest 14. Cron, through bash so the file mode does not matter:
#   25 3 * * * bash ~/live-production/scripts/backup-db.sh >> ~/live-backups/backup.log 2>&1
set -euo pipefail
umask 077

dir="$HOME/live-backups"
mkdir -p "$dir"
cd "$HOME/live-production"

out="$dir/live-$(date +%Y%m%d).tar.gz"
tmp="$out.tmp"
trap 'rm -f -- "$tmp"' EXIT

# pipefail: a backup that stopped half way does not replace yesterday's.
docker compose -f docker-compose.deploy.yml exec -T live \
  python -m rambass.hosted.backup | gzip -c > "$tmp"
gzip -dc "$tmp" | tar -tf - live.db > /dev/null
mv -- "$tmp" "$out"
echo "$(date -Is) wrote $out ($(du -h "$out" | cut -f1))"

# Only files this script names itself.
find "$dir" -maxdepth 1 -name 'live-????????.tar.gz' | sort -r | tail -n +15 | while read -r old; do
  rm -f -- "$old"
  echo "$(date -Is) removed $old"
done
