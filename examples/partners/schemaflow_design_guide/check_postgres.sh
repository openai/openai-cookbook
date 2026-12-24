#!/usr/bin/env bash
# Rehearse only the reviewed template. Never run a file supplied by an agent.
set -euo pipefail
if [[ $# != 1 ]]; then
  echo "Pass the path to the generated SQL for comparison." >&2
  exit 2
fi
candidate=$1
[[ $candidate == /* ]] || candidate="$PWD/$candidate"
CDPATH='' cd -- "$(dirname -- "$0")"
cmp rehearsal.sql "$candidate"

# Ignore connection defaults, startup files and ambient credentials.
for name in "${!PG@}"; do
  unset "$name"
done
unset OPENAI_API_KEY
umask 077
bin="$(pg_config --bindir)"
work="$(mktemp -d /tmp/schemaflow.XXXXXXXX)"
cleanup() {
  if [[ -f "$work/db/postmaster.pid" ]]; then
    "$bin/pg_ctl" -D "$work/db" -m fast -w stop >/dev/null || return 1
  fi
  rm -rf -- "$work"
}
trap cleanup EXIT
"$bin/initdb" -D "$work/db" --no-locale -E UTF8 --auth-local=peer --auth-host=reject > /dev/null
"$bin/pg_ctl" -D "$work/db" -l "$work/server.log" \
  -o "-c listen_addresses='' -c unix_socket_directories=$work" -w start > /dev/null

query() {
  "$bin/psql" -X -qAt -v ON_ERROR_STOP=1 -h "$work" -d postgres "$@"
}

query -f fixture.sql
check_rollback() {
  [[ "$(query -c "SELECT count(*) FROM information_schema.columns
    WHERE table_schema = 'ods' AND table_name = 'ods_customer_profile'
    AND column_name = 'loyalty_tier'")" == 0 ]]
  [[ "$(query -c "SELECT to_regclass('ods.profile_loyalty_idx') IS NULL")" == t ]]
}

query -f rehearsal.sql > "$work/result"
printf '4|3\n1|Gold\n2|\n3|\n4|\n' | cmp - "$work/result"
check_rollback

expect_rejection() {
  query -c "$1"
  if query -f rehearsal.sql > /dev/null 2>"$work/rejection"; then
    echo "Expected a rejected change." >&2
    exit 1
  fi
  grep -Fq "$2" "$work/rejection"
  check_rollback
}

expect_rejection "INSERT INTO core.dim_customer VALUES (1, 'Silver', true)" "duplicate current rows"
query -c "DELETE FROM core.dim_customer WHERE customer_id = 1 AND loyalty_tier = 'Silver'"
expect_rejection "INSERT INTO core.dim_customer VALUES (3, repeat('x', 21), true)" "tier exceeds 20 characters"
echo "PostgreSQL verified the backfill, index, rollback and both rejection cases."
