#!/usr/bin/env bash
# deploy.sh's source_archive (/source.tar.gz; D76, D87): the committed files of HEAD only, under
# shri-health/, with no commit ID in the archive (Q31), replaced whole.
# Run: bash infra/deploy/tests/source_archive_test.sh   (no Docker needed)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
eval "$(sed -n '/^source_archive() {/,/^}/p' "$here/../deploy.sh")"
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
fails=0
fail() { echo "FAIL: $1"; fails=$((fails + 1)); }

repo="$work/repo"; out="$work/state/source"
git init -q "$repo"
git -C "$repo" -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m first
printf 'print("hi")\n' > "$repo/app.py"
git -C "$repo" add app.py
git -C "$repo" -c user.name=t -c user.email=t@example.invalid commit -q -m second
printf 'NOT_COMMITTED=1\n' > "$repo/.env"         # untracked: never in the archive
printf 'changed\n' > "$repo/app.py"               # a working-tree change: the commit's file is

source_archive "$repo" "$out"
[ -f "$out/source.tar.gz" ] || fail "no archive written"
[ ! -e "$out/.source.tar.gz.new" ] || fail "the temporary file was left behind"
listing="$(tar -tzf "$out/source.tar.gz")"
[ "$listing" = "$(printf 'shri-health/\nshri-health/app.py')" ] || fail "unexpected files: $listing"
[ "$(tar -xzOf "$out/source.tar.gz" shri-health/app.py)" = 'print("hi")' ] || fail "not the commit's file"
commit="$(git -C "$repo" rev-parse HEAD)"
if gzip -dc "$out/source.tar.gz" | git get-tar-commit-id >/dev/null 2>&1; then fail "carries a commit ID"; fi
if gzip -dc "$out/source.tar.gz" | grep -aq "$commit"; then fail "names the commit"; fi
[ "$(stat -c %a "$out/source.tar.gz")" = 644 ] || fail "the edge's user can't read it"

# A second release replaces it.
git -C "$repo" checkout -q -- app.py
printf 'v2\n' > "$repo/b.txt"; git -C "$repo" add b.txt
git -C "$repo" -c user.name=t -c user.email=t@example.invalid commit -q -m third
source_archive "$repo" "$out"
tar -tzf "$out/source.tar.gz" | grep -qx 'shri-health/b.txt' || fail "not replaced by the new release"

[ "$fails" = 0 ] && echo "source_archive: all checks passed" || { echo "$fails failed"; exit 1; }
