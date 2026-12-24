#!/usr/bin/env bash
# stash-run-task.sh PLUGIN_ID "Task name" - start a Stash plugin task, for cron jobs.
#
#   STASH_URL=http://localhost:9999 STASH_API_KEY=xxxx bash stash-run-task.sh big-girls "Tag performers"
#
# STASH_API_KEY: Settings > Security > API Key (leave empty if Stash has no login). The variables can also be put in
# a file named .env next to this script (STASH_URL=..., STASH_API_KEY=...).
# Example crontab line (every 6 hours):
#   17 */6 * * * bash /path/to/stash-run-task.sh big-girls "Tag performers" >> /path/to/big-girls-cron.log 2>&1
set -euo pipefail
[[ $# -eq 2 ]] || { echo "usage: $0 PLUGIN_ID \"Task name\""; exit 1; }
ENVF="$(dirname "$(readlink -f "$0")")/.env"
[[ -f "$ENVF" ]] && set -a && . "$ENVF" && set +a
URL="${STASH_URL:-http://localhost:9999}"
BODY=$(python3 -c 'import json,sys; print(json.dumps({"query":"mutation($p: ID!, $t: String!) { runPluginTask(plugin_id: $p, task_name: $t) }","variables":{"p":sys.argv[1],"t":sys.argv[2]}}))' "$1" "$2")
echo "$(date '+%F %T') $1 / $2: $(curl -s -m 60 -H 'Content-Type: application/json' ${STASH_API_KEY:+-H "ApiKey: $STASH_API_KEY"} --data "$BODY" "$URL/graphql")"
