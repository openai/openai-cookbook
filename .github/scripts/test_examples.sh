#!/usr/bin/env bash
# From the repository root, run: bash .github/scripts/test_examples.sh
set -euo pipefail

# Keep live tests off even when a contributor normally runs them locally.
for flag in "${!RUN_LIVE_@}"; do
  unset "$flag"
done
unset OPENAI_API_KEY OPENAI_ADMIN_KEY OPENAI_EXECUTOR_API_KEY RUN_IMAGE_GENERATION HINDI_RUN_ARCHIVE RUN_SKILLS_API
export MPLBACKEND=Agg

run_uv() {
  uv run --no-env-file --python 3.14 "$@"
}

# Use the repository's locked Ruff for examples without their own linter.
checks_dir="$PWD/ci"
run_ruff() {
  uv run --no-env-file --project "$checks_dir" --locked ruff "$@"
}

(
  cd examples/partners/AWS/chatgpt_agents_sdk_aws_agentcore_cookbook/runtime-agent
  # Keep the offline AWS tests independent of local profiles and instance metadata.
  unset AWS_PROFILE AWS_DEFAULT_PROFILE AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
  unset AWS_REGION AWS_DEFAULT_REGION COOKBOOK_EXECUTION_MODE FLIGHT_DATA_SOURCE
  export AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null AWS_EC2_METADATA_DISABLED=true
  run_uv --isolated --locked --extra dev ty check
  run_uv --isolated --locked --extra dev python -m pytest -q tests
)

# The policy and commerce examples use Python 3.12. Isolate their SDK versions.
(
  unset AWS_PROFILE AWS_DEFAULT_PROFILE AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
  unset AWS_REGION AWS_DEFAULT_REGION AGENTCORE_EXECUTION_ROLE_ARN BEDROCK_BASE_URL
  export AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null AWS_EC2_METADATA_DISABLED=true
  run_example_312() {
    uv run --python 3.12 --isolated --no-env-file "$@"
  }
  run_example_312 --with-requirements examples/partners/AWS/bedrock-requirements.txt \
    python -m unittest examples.partners.AWS.tests.test_bedrock_prompt_caching
  (cd examples/partners/AWS
    # Deployment uses a separate project with its own SDK pins.
    uv lock --dry-run --python 3.12 --project prior_authorization_agentcore/runtime_source
    run_example_312 --with-requirements prior_authorization_agentcore/requirements.txt python test_prior_authorization.py
    run_example_312 --with-requirements aml-requirements.txt python test_aml_review.py
    run_example_312 --with-requirements aml-requirements.txt python aml_review.py
    run_example_312 --with-requirements bedrock-requirements.txt python test_bedrock_responses.py
    run_example_312 --with-requirements bedrock-requirements.txt python bedrock_responses.py
    cd controlled_agentic_commerce_with_agentcore_payments
    run_example_312 --group dev ruff check src tests purchase.py
    run_example_312 --group dev ruff format --check src tests purchase.py
    run_example_312 --group dev python purchase.py
    run_example_312 --group dev python -m pytest -q tests
  )
  (cd examples/agents_sdk/computer_use_with_daytona
    run_example_312 --with-requirements requirements.txt python test_register.py
    run_example_312 --with-requirements requirements.txt python register.py
  )
  run_example_312 python examples/vector_databases/oracle_db/test_research_memory.py
  run_example_312 python examples/vector_databases/oracle_db/research_memory.py
  run_example_312 python examples/gpt-oss/test_examples.py
  run_example_312 python examples/gpt-oss/fact_check.py
  run_example_312 python examples/gpt-oss/finetune.py plan
)

# Exercise all 992 synthetic traces without calling the embeddings API.
(
  cd examples/partners/macro_evals_for_agentic_systems
  test -f test_macro.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_macro.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/agent_optimization
  test -f test_support.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_support.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

# Each executable test script declares its own dependencies.
run_script() {
  echo "Testing $1"
  run_uv --script "$1" -v
}

(
  tests=examples/utils/test_embeddings_utils.py
  run_script "$tests"
  run_ruff check --select E4,E7,E9,F,I,B,UP,S --target-version py312 "$tests"
  run_ruff format --check "$tests"
)

(
  cd examples/prompting/personalities
  test -f test_compare.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_compare.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 examples/csv_insights_skill examples/test_skills_in_api.py
run_ruff format --check examples/csv_insights_skill examples/test_skills_in_api.py

(
  processor=examples/api_request_parallel_processor.py
  tests=examples/parallel_requests/test_processor.py
  run_script "$tests"
  run_uv --script "$processor" --help >/dev/null
  run_ruff check --select E4,E7,E9,F,I,B,UP,S --target-version py311 "$processor" "$tests"
  run_ruff format --check "$processor" "$tests"
)

(
  cd examples/gpt_live_guardrails
  test -f test_cli.py
  test -f test_policies.py
  test -f test_guardrail_runtime.py
  test -f test_recorded_demos.py
  run_uv --isolated --no-project python -I -S guardrails.py
  run_uv --isolated --no-project --with-requirements requirements-mic.txt python -m unittest discover -v
  run_ruff check --select E4,E7,E9,F,B --target-version py311 .
  run_ruff check --select I,UP --target-version py311 guardrails.py policies.py recordings.py test_cli.py test_policies.py test_recorded_demos.py
  run_ruff format --check guardrails.py policies.py recordings.py test_cli.py test_policies.py test_recorded_demos.py
)

(
  cd examples/multimodal/floorplan
  test -f test_evaluate.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_evaluate.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

for app in data_analyst document_review github_issues sev_bot slack_bot; do
  run_script "examples/agents_api/apps/$app/test_$app.py"
done

(
  cd examples/agents_api/apps/data_analyst
  run_uv main.py --help
  run_ruff check --select E4,E7,E9,F,I,B,UP,S --target-version py314 ./*.py
  run_ruff format --check ./*.py
)

(
  cd examples/agents_api/migrate-from-claude-managed-agents
  test -f test_orders.py
  run_uv python orders.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_orders.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP,S --target-version py311 ./*.py
  run_ruff format --check ./*.py
)

(
  cd examples/audio/diarization/sample
  test -f test_sample.py
  test -f test_evaluate.py
  run_uv --with-requirements requirements.txt --with-requirements requirements-eval.txt python -m unittest discover -v
  run_ruff check --select E4,E7,E9,F,I --target-version py312 .
  run_ruff format --check .
)

(
  cd examples/audio/speaker_aware_meeting_intelligence/sample
  test -f test_brief.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_brief.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/agents_api/sandboxes/vercel/webhook_managed
  npm ci --ignore-scripts --no-audit --no-fund
  npm run check
)

for provider in aws blaxel cloudflare databricks daytona digitalocean docker e2b modal oci vercel; do
  run_script "examples/agents_api/sandboxes/$provider/application_managed/test_${provider}_lifecycle.py"
done

(
  cd examples/agents_sdk/context_personalization
  test -f test_concierge.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_concierge.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/agents_sdk/sandboxed-code-migration
  test -f tests/test_migration_fixture.py
  run_uv --with-requirements requirements.txt ruff check --select E4,E7,E9,F,I,B,UP --target-version py310 src tests evals.py
  run_uv --with-requirements requirements.txt python -m pytest -q tests
)

run_script examples/test_skills_in_api.py

(
  cd examples/agents_sdk/migrate-from-claude-agent-sdk
  test -f test_flight_migration.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_flight_migration.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/multimodal/transparent_assets
  test -f test_assets.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_assets.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/partners/harness_aware_plugin_evals
  test -f tests/test_grading.py
  test -f tests/test_provider.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s tests -t . -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/partners/temporal_agents_with_knowledge_graphs
  test -f test_temporal_agents.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_temporal_agents.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

# Exercise both local scanners without fetching the training repository.
(
  cd examples/agents_sdk/security_scanners
  test -f test_review.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_review.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/agents_sdk/session_memory
  test -f test_session_memory.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_session_memory.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/agents_sdk/deployment_manager
  suites=(
    test_dockerfile_writer test_local_deploy test_ports test_request_validation
    test_run_errors test_runner test_start_manager test_timeline
    test_trace_capture test_trace_store
  )
  for suite in "${suites[@]}"; do
    test -f "tests/$suite.py"
  done
  run_uv --isolated --locked --no-dev python -m unittest discover -s tests -t . -v
  files=(
    app/main.py app/models.py app/project_inspector.py app/runner.py app/store.py
    scripts/start_manager.py scripts/local_deploy.py
    tests/test_request_validation.py tests/test_ports.py tests/test_local_deploy.py
    tests/test_runner.py
  )
  run_uv --isolated --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py312 "${files[@]}"
  run_uv --isolated --locked ruff format --check "${files[@]}"
  node --test tests/runList.test.js
)

# Discovery puts the example's own modules on the import path. Guard against
# an accidental deletion turning discovery into a successful zero-test run.
test -f examples/decisions/test_customer_request_routing.py
run_uv python -m unittest discover -s examples/decisions -p test_customer_request_routing.py -v
(
  cd examples/decisions
  bash -n run_demo.sh
  files=(routing.py run_customer_request_routing.py test_customer_request_routing.py)
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py310 "${files[@]}"
  run_ruff format --check "${files[@]}"
)

(
  cd examples/audio/transcription_migration
  test -f test_transcribe.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_transcribe.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/audio/sop_voice_workflows
  export PYTHONPATH="$PWD"
  test -f tests/test_cli.py
  run_uv --isolated --with-requirements requirements-dev.txt ruff check --select E4,E7,E9,F,UP --target-version py312 .
  run_uv --isolated --with-requirements requirements-dev.txt python -m pytest -q
)

(
  cd examples/audio/audio_understanding_voice_tuning
  test -f tests/test_cli.py
  test -f tests/test_experiments.py
  run_ruff check --select E4,E7,E9,F,B --target-version py311 .
  run_uv --isolated --no-project python -I -S voice_tuning.py
  run_uv --isolated --no-project --with-requirements requirements.txt python -m unittest discover -s tests -v
)

(
  cd examples/audio/duplex_voice_agent_evaluation
  npm --prefix frontend ci --ignore-scripts --no-audit --no-fund
  npm --prefix frontend run build
  uv build --wheel --list | grep -F 'run_harness/visualization/dist/index.html'
  # Exercise deterministic contracts in each harness alongside the viewer.
  run_uv --locked --extra viewer pytest -q \
    assistants/tests/test_security_hardening.py::test_audio_trace_resolves_redaction_once_per_stream \
    assistants/tests/test_security_hardening.py::test_audio_traces_reuse_environment_name_checks \
    assistants/tests/test_security_hardening.py::test_trace_redaction_tracks_environment_changes \
    assistants/tests/test_security_hardening.py::test_artifact_writers_create_private_files_and_directories \
    assistants/tests/test_security_hardening.py::test_private_writes_tighten_existing_file_and_refuse_links \
    assistants/tests/test_client_delegation.py::test_delegation_preserves_nullable_arguments \
    assistants/tests/test_restaurant_baseline.py \
    crawl_harness/tests/test_artifact_safety.py \
    crawl_harness/tests/test_audio_cache.py::test_cached_caller_recordings_are_ignored_and_excluded_from_distributions \
    crawl_harness/tests/test_speech.py \
    crawl_harness/tests/test_harness_config.py \
    crawl_harness/tests/test_argument_matching.py \
    crawl_harness/tests/test_grader_validation.py \
    crawl_harness/tests/test_required_tool_progress.py \
    walk_harness/tests/test_walk_harness.py::test_walk_dataset_reuses_crawl_restaurant_examples_and_explicit_recordings \
    run_harness/tests/test_result_schema.py \
    run_harness/tests/test_viewer_activity.py run_harness/tests/test_viewer_delegations.py \
    run_harness/tests/test_run_visualization.py run_harness/tests/test_viewer_server.py
  viewer_files=(run_harness/visualization/{export_viewer,server}.py run_harness/tests/test_viewer_{activity,server}.py)
  run_uv --locked ruff check "${viewer_files[@]}"
  run_uv --locked ruff format --check "${viewer_files[@]}"
)

(
  cd examples/evals/imagegen_evals
  test -f test_image_evals.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_image_evals.py -v
  run_ruff check --select E4,E7,E9,F,I,B --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/evals/realtime_evals
  # A plain install must exclude the optional development tools.
  uv export --locked --no-header | diff -u <(uv export --locked --no-dev --no-header) -
  # Verify the data and the CLI imports without installing plot or viewer packages.
  run_uv --isolated --locked --no-dev python main.py
  for harness in crawl walk run; do
    run_uv --isolated --locked --no-dev python "${harness}_harness/run_realtime_evals.py" --help > /dev/null
  done
  run_uv --isolated --locked --group dev ruff check .
  run_uv --isolated --locked --group dev ty check
  run_uv --isolated --locked --group dev python -m pytest -q tests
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
  cd examples/evaluation/topk
  test -f test_topk_eval.py
  run_uv --no-project python -m unittest discover -s . -p test_topk_eval.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/evaluation/promptfoo_migration
  test -f test_migration.py
  run_uv python -m unittest discover -s . -p test_migration.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/partners/schemaflow_design_guide
  test -f test_schemaflow.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_schemaflow.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

run_if_present examples/agents_sdk/test_agent_improvement_workspace.py

(
  cd examples/agents_sdk/agent_improvement
  test -f test_loop.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_loop.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 *.py ../test_agent_improvement_workspace.py
  run_ruff format --check *.py ../test_agent_improvement_workspace.py
)

(
  cd examples/agents_sdk/evidence_review
  test -f test_evidence_review.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_evidence_review.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

run_if_present examples/chatgpt/daily_usage_limits/scripts/test_package_starter.py
run_if_present examples/chatgpt/workspace_agents/test_workspace_agent_trigger.py
run_if_present examples/chatgpt/sharepoint_site_access/test_sharepoint_site_access_admin.py
run_if_present examples/codex/test_iterative_repair.py

test_codex_example() (
  cd "examples/codex/$1"
  test -f "$2"
  run_uv python -m unittest discover -s . -p "$2" -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

test_codex_example goals test_checkout.py
test_codex_example workflow_review test_review_plan.py
test_codex_example reporting_parity test_report.py

(
  cd examples/codex/iterative_repair
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 . ../test_iterative_repair.py
  run_ruff format --check . ../test_iterative_repair.py
)

run_if_present examples/decisions/product_content_review/test_product_content_review.py \
  --with-requirements examples/decisions/product_content_review/requirements.txt

(
  cd examples/multimodal/document_understanding
  test -f test_documents.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_documents.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/codex/prompting
  test -f test_prompting.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_prompting.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/completions_usage_api
  test -f tests/test_completions_usage_api.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s tests -p test_completions_usage_api.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/decisions/product_content_review
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)

(
  cd examples/responses/run_budget
  test -f test_controller.py
  run_uv --with-requirements requirements.txt python -m unittest discover -s . -p test_controller.py -v
  run_ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
  run_ruff format --check .
)
