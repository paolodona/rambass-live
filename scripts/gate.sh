#!/usr/bin/env bash
# Every check a deploy needs: ruff, pytest (in 4 parallel shards) and the web tests.
# Run by scripts/deploy.sh, scripts/deploy-production.ps1 and the Deploy workflow.
set -euo pipefail
cd "$(dirname "$0")/.."
for tool in uv node ffmpeg; do command -v "$tool" >/dev/null || { echo "gate: $tool is not installed" >&2; exit 1; }; done

run=(uv run --frozen --extra server --extra dev)
"${run[@]}" ruff check .

# Biggest file first onto the lightest shard. A new test file is picked up by itself.
shards=4
sizes=(0 0 0 0) groups=("" "" "" "")
while read -r size file; do
  low=0
  for i in $(seq 1 $((shards - 1))); do [ "${sizes[$i]}" -ge "${sizes[$low]}" ] || low=$i; done
  sizes[$low]=$((sizes[$low] + size))
  groups[$low]+="$file"$'\n'
done < <(find tests -name 'test_*.py' -exec wc -c {} + | grep -v ' total$' | sort -rn)

logs=$(mktemp -d)
trap 'rm -rf "$logs"' EXIT
pids=()
for i in $(seq 0 $((shards - 1))); do
  # Sorted, so the files of one folder stay together: pytest 9 loses a folder's conftest
  # fixtures when its files are given in between another folder's.
  mapfile -t files < <(printf '%s' "${groups[$i]}" | sort)
  "${run[@]}" --no-sync pytest -q -p no:cacheprovider "${files[@]}" >"$logs/$i.log" 2>&1 &
  pids+=($!)
done
failed=0
for i in $(seq 0 $((shards - 1))); do
  if wait "${pids[$i]}"; then
    echo "  shard $((i + 1)): $(tail -n 1 "$logs/$i.log")"
  else
    failed=1
    echo "  shard $((i + 1)) FAILED:"
    tail -n 60 "$logs/$i.log"
  fi
done
[ "$failed" = 0 ] || exit 1

node --test --test-reporter=dot web/tests/*.test.*js
echo "Gate passed."
