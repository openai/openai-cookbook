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
helper="$PWD/check_fields.mts"
node "$helper" config "$report" > "$work/checks.json"
cd "$work"
env -i PATH="$PATH" HOME="$work" CI=1 PROMPTFOO_CONFIG_DIR="$work" \
  PROMPTFOO_DISABLE_TELEMETRY=true PROMPTFOO_DISABLE_UPDATE=true \
  PROMPTFOO_DISABLE_SHARING=true PROMPTFOO_DISABLE_TEMPLATE_ENV_VARS=true \
  node "$runner" eval -c checks.json -o report.json \
    --no-cache --no-write --no-table --no-share --no-progress-bar
node "$helper" verify report.json
