#!/usr/bin/env bash
# Prompt only for an explicit live run from an interactive terminal.
set +x
set -euo pipefail
script_dir="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
runner="$script_dir/run_customer_request_routing.py"
live=0
for arg in "$@"; do
  case "$arg" in
    --help|-h|--preview) exec python3 "$runner" "$@" ;;
    --live) live=1 ;;
  esac
done
if [[ "$live" == 1 && -z "${OPENAI_API_KEY:-}" ]]; then
  if [[ ! -t 0 ]] || ! IFS= read -r -s -p "Paste API key (hidden): " OPENAI_API_KEY; then
    printf '%s\n' "Set OPENAI_API_KEY for a live run. No requests sent." >&2
    exit 1
  fi
  printf '\n'
  export OPENAI_API_KEY
fi
exec python3 "$runner" "$@"
