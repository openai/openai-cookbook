#!/usr/bin/env bash
# Build a fixed local Promptfoo config. Never execute configuration from a report.
set -euo pipefail
if [[ $# != 1 ]]; then
  echo "Pass the generated review.json path." >&2
  exit 2
fi
report=$1
[[ $report == /* ]] || report="$PWD/$report"
CDPATH='' cd -- "$(dirname -- "$0")"
runner="$PWD/../../agents_sdk/agent_improvement/node_modules/promptfoo/dist/src/entrypoint.js"
if [[ ! -f "$runner" ]]; then
  echo "Install the locked Promptfoo dependency as described in the README." >&2
  exit 1
fi
umask 077
work="$(mktemp -d /tmp/schemaflow-evals.XXXXXXXX)"
trap 'rm -rf -- "$work"' EXIT
node - "$report" > "$work/checks.json" <<'JS'
const fs = require('node:fs')
const {isDeepStrictEqual: same} = require('node:util')
const {change, impact, plan} = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'))
// Feed the template only constants, never file references or user text.
const fields = {
  column: same([change.target_table, change.column, change.data_type, change.nullable],
    ['ODS.ODS_CUSTOMER_PROFILE', 'LOYALTY_TIER', 'VARCHAR(20)', true]),
  backfill: same([change.source_table, change.join_key, change.only_current],
    ['CORE.DIM_CUSTOMER', 'CUSTOMER_ID', true]),
  index: change.unique_index === false && same(change.index_columns, ['CUSTOMER_ID', 'LOYALTY_TIER']),
  impact: same(impact, {
    downstream: ['CORE.VW_CUSTOMER_PROFILE', 'MARTS.CUSTOMER_LOYALTY_SUMMARY'],
    reject_duplicate_current_rows: true, reject_oversized_tiers: true, preserve_unmatched_rows: true,
  }),
  rehearsal: same(plan.steps, ['check_inputs', 'add_column', 'backfill', 'create_index', 'verify', 'rollback']),
}
const tests = Object.entries(fields).map(([description, ok]) => ({
  description,
  vars: {field: ok ? 'match' : 'drift'},
  assert: [{type: 'equals', value: 'match'}],
}))
console.log(JSON.stringify({prompts: ['{{field}}'], providers: ['echo'], tests}))
JS
cd "$work"
env -i PATH="$PATH" HOME="$work" CI=1 PROMPTFOO_CONFIG_DIR="$work" \
  PROMPTFOO_DISABLE_TELEMETRY=true PROMPTFOO_DISABLE_UPDATE=true \
  PROMPTFOO_DISABLE_SHARING=true PROMPTFOO_DISABLE_TEMPLATE_ENV_VARS=true \
  node "$runner" eval -c checks.json -o report.json \
    --no-cache --no-write --no-table --no-share --no-progress-bar
node - <<'JS'
const rows = require('./report.json').results.results
const expected = ['backfill', 'column', 'impact', 'index', 'rehearsal']
const names = rows.map(row => row.testCase.description).sort()
if (JSON.stringify(names) !== JSON.stringify(expected) ||
    rows.some(row => row.success !== true || row.provider.id !== 'echo')) {
  throw new Error('Expected five passing local checks.')
}
JS
