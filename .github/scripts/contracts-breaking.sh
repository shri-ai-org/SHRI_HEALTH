#!/usr/bin/env bash
# The contracts workflow's breaking-change step (CONTRACT_GOVERNANCE §4.2), run from contracts/.
# Wraps Vimal's scripts/check-breaking.sh and adds one case: when the base branch's bundle
# can't be read (for example a duplicate key on main), only the comparison is skipped. The head
# bundle must still be readable, the earlier steps (lint, bundle up to date, operations map)
# have already run on it, and the PR then needs breaking-change-approved from the approver, as
# for a breaking change. Any other tool failure is never approved by the label.
#   BASE_REF, ACTION, LABEL, SENDER, APPROVER: as the workflow sets them.
set -euo pipefail

BUNDLE=contracts/openapi/dist/shri-health.bundled.yaml

approved() {
  [ "${ACTION:-}" = labeled ] && [ "${LABEL:-}" = breaking-change-approved ] \
    && [ -n "${APPROVER:-}" ] && [ "${SENDER:-}" = "$APPROVER" ]
}

# 0 readable, 1 not readable (oasdiff can't load it, compared with itself).
readable() {
  local rc=0
  "$BIN" breaking "$1" "$1" --fail-on WARN >/dev/null 2>&1 || rc=$?
  [ "$rc" -eq 0 ]
}

base_unreadable=no
if git cat-file -e "${BASE_REF}:${BUNDLE}" 2>/dev/null; then
  bash scripts/install-oasdiff.sh >/dev/null
  BIN="$(ls .tools/oasdiff-*/oasdiff | head -n 1)"
  BASE_FILE="$(mktemp --suffix=.yaml)"
  trap 'rm -f "$BASE_FILE"' EXIT
  git show "${BASE_REF}:${BUNDLE}" > "$BASE_FILE"
  if ! readable openapi/dist/shri-health.bundled.yaml; then
    echo "::error::This branch's bundled contract can't be read by oasdiff. Fix the bundle; the label never approves this."
    exit 1
  fi
  readable "$BASE_FILE" || base_unreadable=yes
fi

if [ "$base_unreadable" = yes ]; then
  echo "::notice::The bundle on ${BASE_REF} can't be read, so the breaking comparison is skipped. Every other contract check ran on this branch's bundle."
  if approved; then
    echo "Comparison skipped and approved by $APPROVER, who applied breaking-change-approved to this commit."
    exit 0
  fi
  echo "::error::With no comparison possible, $APPROVER must apply breaking-change-approved after the latest commit (remove and re-apply it after any new push)."
  exit 1
fi

rc=0
bash scripts/check-breaking.sh || rc=$?
if [ "$rc" -eq 0 ]; then exit 0; fi
if [ "$rc" -ne 3 ]; then
  echo "::error::The breaking-change check could not run (exit $rc). A tool failure is never approved by the label."
  exit 1
fi
if approved; then
  echo "Breaking change approved by $APPROVER, who applied breaking-change-approved to this commit."
  exit 0
fi
echo "::error::Breaking contract change. $APPROVER must apply the breaking-change-approved label after the latest commit (remove and re-apply it after any new push)."
exit 1
