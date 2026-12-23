#!/usr/bin/env bash
# From the repository root, run: bash .github/scripts/test_examples.sh
set -euo pipefail

# Keep live tests off even when a contributor normally runs them locally.
for flag in "${!RUN_LIVE_@}"; do
  unset "$flag"
done
unset OPENAI_API_KEY OPENAI_EXECUTOR_API_KEY RUN_IMAGE_GENERATION HINDI_RUN_ARCHIVE RUN_SKILLS_API
export MPLBACKEND=Agg

run_uv() {
  uv run --no-env-file --python 3.14 "$@"
}

# Each executable test script declares its own dependencies.
run_script() {
  echo "Testing $1"
  run_uv --script "$1" -v
}

for app in document_review github_issues sev_bot slack_bot; do
  run_script "examples/agents_api/apps/$app/test_$app.py"
done

for provider in aws blaxel cloudflare databricks daytona digitalocean docker e2b modal oci vercel; do
  run_script "examples/agents_api/sandboxes/$provider/application_managed/test_${provider}_lifecycle.py"
done

run_script examples/test_skills_in_api.py
run_script examples/multimodal/test_transparent_image_assets.py

# Discovery puts the example's own modules on the import path. Guard against
# an accidental deletion turning discovery into a successful zero-test run.
test -f examples/decisions/test_customer_request_routing.py
run_uv python -m unittest discover -s examples/decisions -p test_customer_request_routing.py -v

(
  cd examples/audio/audio_understanding_voice_tuning
  test -f tests/test_notebook_replay.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s tests -v
)

# These tests arrive in separate changes. Once a suite reaches main, deleting
# it from a pull request must fail. The first parent is the base of the PR.
run_if_present() {
  local file=$1
  shift
  if [[ -f "$file" ]] || git cat-file -e "HEAD^1:$file" 2>/dev/null; then
    echo "Testing $file"
    run_uv "$@" python "$file" -v
  fi
}

(
  cd examples/evaluation/promptfoo_migration
  test -f test_migration.py
  run_uv python -m unittest discover -s . -p test_migration.py -v
  run_uv --with ruff==0.17.8 ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_uv --with ruff==0.17.8 ruff format --check .
)

(
  cd examples/partners/schemaflow_design_guide
  test -f test_schemaflow.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_schemaflow.py -v
  run_uv --with ruff==0.17.8 ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_uv --with ruff==0.17.8 ruff format --check .
)

run_if_present examples/agents_sdk/test_agent_improvement_workspace.py

(
  cd examples/agents_sdk/agent_improvement
  test -f test_loop.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_loop.py -v
  run_uv --with ruff==0.17.8 ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 *.py ../test_agent_improvement_workspace.py
  run_uv --with ruff==0.17.8 ruff format --check *.py ../test_agent_improvement_workspace.py
)

(
  cd examples/agents_sdk/evidence_review
  test -f test_evidence_review.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_evidence_review.py -v
  run_uv --with ruff==0.17.8 ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_uv --with ruff==0.17.8 ruff format --check .
)

run_if_present examples/chatgpt/daily_usage_limits/scripts/test_package_starter.py
run_if_present examples/chatgpt/workspace_agents/test_workspace_agent_trigger.py
run_if_present examples/codex/test_iterative_repair.py

test_codex_example() (
  cd "examples/codex/$1"
  test -f "$2"
  run_uv python -m unittest discover -s . -p "$2" -v
  run_uv --with ruff==0.17.8 ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_uv --with ruff==0.17.8 ruff format --check .
)

test_codex_example goals test_checkout.py
test_codex_example workflow_review test_review_plan.py
test_codex_example reporting_parity test_report.py

(
  cd examples/codex/iterative_repair
  run_uv --with ruff==0.17.8 ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 . ../test_iterative_repair.py
  run_uv --with ruff==0.17.8 ruff format --check . ../test_iterative_repair.py
)

run_if_present examples/decisions/product_content_review/test_product_content_review.py \
  --with-requirements examples/decisions/product_content_review/requirements.txt
run_if_present examples/multimodal/test_document_understanding.py \
  --with openai --with pillow --with ipython
