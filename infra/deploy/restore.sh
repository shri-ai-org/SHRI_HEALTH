#!/usr/bin/env bash
# The restore drill (Q25's restore drills, before RDS takes them over, ADR-0012):
#   infra/deploy/restore.sh --check /etc/shri/deploy.env [DUMP]
# restores the newest backup of the application database (backend/app/db/tools/backup_db.sh's
# dumps in SHRI_BACKUP_DIR, default SHRI_STATE_DIR/backups), or DUMP, into a throwaway database,
# runs server_check against it and drops it. The live database is never touched. Set
# SERVER_CHECK_PATIENTS to the patient count the backup should hold (server_check's default
# otherwise). It runs as the deploy kit does (the settings file, the compose project).
set -euo pipefail
[ "${1:-}" = --check ] && { [ $# -eq 2 ] || [ $# -eq 3 ]; } \
    || { echo "usage: restore.sh --check SETTINGS_FILE [DUMP]" >&2; exit 2; }
shift
exec "$(dirname "$0")/deploy.sh" restore-check "$@"
