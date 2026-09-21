#!/usr/bin/env bash
# Kill the worker mid-run and prove the run still finishes, exactly once.
#
#   scripts/crash_test.sh
#
# Expects the stack to be up:
#   POSTGRES_PORT=5433 API_PORT=8001 docker compose -p opportunity-engine up -d api worker
set -euo pipefail

PROJECT=${PROJECT:-opportunity-engine}
API=${API:-http://localhost:8001}
COMPOSE="docker compose -p $PROJECT"

count() { # rows matching a table expression
  $COMPOSE exec -T db psql -qtAX -U opportunity -d opportunity -c "SELECT count(*) FROM $1;"
}

items_before=$(count raw_items)
snapshots_before=$(count source_snapshots)

run=$(curl -sS -X POST "$API/api/runs" -H 'Content-Type: application/json' \
  -H 'X-Requested-With: OpportunityEngine' -d '{"country":"US","limit":10}' |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
echo "queued run $run"

# Wait until a task is actually running, so the kill really interrupts work.
for _ in $(seq 1 150); do
  running=$(count "tasks WHERE status = 'running'")
  [ "$running" = "0" ] || break
  sleep 0.2
done
test "$running" != "0" || { echo "FAIL: no task started, nothing to interrupt"; exit 1; }
interrupted=$($COMPOSE exec -T db psql -qtAX -U opportunity -d opportunity \
  -c "SELECT key FROM tasks WHERE status = 'running' LIMIT 1;")
$COMPOSE kill -s KILL worker >/dev/null
echo "worker killed while $interrupted was running"

$COMPOSE up -d worker >/dev/null
echo "worker restarted; waiting for the run to finish"

for _ in $(seq 1 90); do
  status=$(curl -sS "$API/api/runs/$run" | python3 -c 'import json,sys; print(json.load(sys.stdin)["status"])')
  [ "$status" = "running" ] || break
  sleep 2
done

curl -sS "$API/api/runs/$run" | python3 -c '
import json, sys
run = json.load(sys.stdin)
print("run", run["status"])
for task in run["tasks"]:
    print(" ", task["key"].split(":")[-1], task["status"], "attempts", task["attempts"])
'

items_after=$(count raw_items)
snapshots_after=$(count source_snapshots)
duplicate_urls=$(count "(SELECT url FROM raw_items GROUP BY url HAVING count(*) > 1) d")
echo "raw_items $items_before -> $items_after, snapshots $snapshots_before -> $snapshots_after"

test "$status" != "running" || { echo "FAIL: run never finished"; exit 1; }
test "$duplicate_urls" = "0" || { echo "FAIL: $duplicate_urls duplicated URLs"; exit 1; }
test "$((snapshots_after - snapshots_before))" -le 2 || { echo "FAIL: snapshots duplicated"; exit 1; }
retried=$(count "tasks WHERE attempts > 1")
test "$retried" != "0" || { echo "FAIL: nothing was retried, the kill did not interrupt a task"; exit 1; }
echo "PASS: run recovered after the kill, no duplicated evidence"
