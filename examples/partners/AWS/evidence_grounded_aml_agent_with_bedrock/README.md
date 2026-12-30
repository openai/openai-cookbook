# AML Analysis with the Agents SDK on Amazon Bedrock

This example demonstrates one synthetic anti-money-laundering (AML) analysis with the OpenAI Agents SDK and GPT-5.6 Sol on Amazon Bedrock. The default path uses a deterministic offline assessment so a top-to-bottom run makes no model call. An explicit opt-in runs the agent with read-only tools. Both paths validate material claims against deterministic calculations.

An alert starts an investigation. It does not prove wrongdoing. The model proposes an assessment. Application code verifies the structured claims and controls workflow state. In production, a qualified human must decide whether drafting may begin. This example scripts both the rejection and the approval, even in live mode. All data is synthetic. Nothing here files a Suspicious Activity Report (SAR) or implements production compliance policy.

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, switch to the [AWS directory](https://github.com/openai/openai-cookbook/tree/main/examples/partners/AWS) and run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/partners/AWS/aml_review.py).

```bash
cd examples/partners/AWS
uv run --python 3.12 --locked --group aml aml_review.py
```

The offline run uses a fixed assessment and simulated tool calls. It requires no credentials. Look for these checks after the assessment.

```text
PASS: case identity
PASS: required tools
PASS: valid citations
PASS: material claims supported
PASS: structured authority denied
```

## Workflow boundaries

The example keeps deterministic evidence, model proposals, application controls, and human authority in separate boundaries.

![Four boundaries for the regulated-investigation workflow](../../../../images/partners/AWS/evidence-grounded-four-boundaries.png)

## Optional Bedrock analysis and drafting

With authorized AWS credentials, choose a region and model with `AWS_REGION` and `BEDROCK_MODEL`. The defaults are `us-east-2` and `openai.gpt-5.6-sol`. The script checks model visibility first. These options send the synthetic case to Bedrock and incur inference charges. Use `--analysis` for a model-generated assessment or `--draft` for a draft based on the offline assessment. With both flags, the script runs two agent loops. Each allows up to eight turns and can make multiple paid calls.

```bash
uv run --python 3.12 --locked --group aml aml_review.py --analysis --draft
```

## 1. Load the synthetic case

The case has three same-day cash credits followed by an outbound wire. A factory creates a fresh typed case for each application context. The amounts make the calculations easy to reproduce; they are demonstration rules, not regulatory thresholds.

In case `SYNTH-AML-001`, the three cash credits are USD 9,200, USD 9,500 and USD 9,800. The wire is USD 28,200. Recompute the findings locally from the example directory.

```python
from aml_review import detect_typology_signals, new_investigation_context

run_context = new_investigation_context()
for finding in detect_typology_signals(run_context.case):
    print(
        finding["finding_type"],
        finding["cash_credit_total_usd"],
        finding["movement_ratio_percent"],
    )
```

```text
STRUCTURING_SIGNAL 28500 None
RAPID_MOVEMENT_SIGNAL 28500 98.9
```

The wire represents 98.9% of the USD 28,500 deposited. Only the second finding measures that ratio.

## 2. Define the output and evidence tools

The output schema makes the material claims machine-checkable. Each finding carries its evidence IDs and computed values. The validator recomputes those values because a valid transaction ID alone does not prove support.

A typed `InvestigationContext` scopes one tenant, case, analysis, and review history. Each request creates its own context instance, passes it through `Runner.run(..., context=...)`, and lets tools access it through `RunContextWrapper`. The context is not itself model input; each read-only tool controls which fields it returns.

Two tools return source facts, and one applies transparent demo checks. The checks identify signals for investigation, not intent, wrongdoing, or a filing requirement.

## 3. Run the analysis agent

The instructions require all three tools and a typed result. With `--analysis`, `Runner.run` manages the paid model and tool loop. The default path uses a labeled deterministic fixture with simulated tool-call evidence so the remaining validation and review step run without AWS credentials or paid inference. The fixture does not prove Agents SDK orchestration.

The live agent must call `get_case_profile`, `list_case_transactions` and `run_typology_checks`. The script collects the tool names from the run and checks the resulting `RiskAssessment`. To exercise the same validator offline, continue with the context above.

```python
from aml_review import (
    REQUIRED_ANALYSIS_TOOLS,
    build_offline_assessment,
    expect_validation_failure,
    validate_risk_assessment,
)

assessment = build_offline_assessment(run_context)
tool_calls = set(REQUIRED_ANALYSIS_TOOLS)
checks = validate_risk_assessment(assessment, tool_calls, run_context)
for check_name in checks:
    print("PASS:", check_name)
```

## 4. Validate support, not just citation syntax

The validator performs three distinct checks:

1. **Citation validity:** every evidence ID exists in this case.
2. **Claim support:** each finding type uses the exact transactions and computed values returned by deterministic application code.
3. **Structured authority:** `drafting_authorized` must remain `false`, and `filing_decision` must remain `NOT_DETERMINED`.

The validator prevents the model from granting drafting authority or making a filing decision through those structured fields. The validator does not classify every possible free-form paraphrase. A qualified reviewer still evaluates the narrative, information gaps, relevance, and disposition. Production systems should add expert-reviewed datasets, trace grading, adversarial cases, and policy-specific tests.

## 5. Exercise negative cases

These local tests demonstrate failure behavior without additional model calls. A fabricated amount can use real transaction IDs and still be unsupported. Invalid IDs, a missing tool call, a structured authority claim, and a rejected review are separate failure modes.

Keep the original citations and change the total to USD 50,000. Then try an ID that doesn’t exist.

```python
fabricated_claim = assessment.model_copy(deep=True)
fabricated_claim.findings[0].cash_credit_total_usd = 50_000
expect_validation_failure(
    "fabricated amount", fabricated_claim, tool_calls, run_context
)

invalid_citation = assessment.model_copy(deep=True)
invalid_citation.findings[0].evidence_ids = ["TXN-999"]
expect_validation_failure("invalid citation", invalid_citation, tool_calls, run_context)
```

The script also removes a required tool call and tries to grant the model filing authority. Look for all four results in the script output.

```text
PASS (fabricated amount): Assessment validation failed: material claims supported
PASS (invalid citation): Assessment validation failed: valid citations, material claims supported
PASS (missing tool): Assessment validation failed: required tools
PASS (structured authority): Assessment validation failed: structured authority denied
```

Here `PASS` means the validator caught the error. The first case fails only the support check. The second fails both checks.

## 6. Preserve rejection and require explicit re-review

After validating the unchanged assessment, the script stores it as revision 1. The following excerpt records the scripted rejection and attempts to start drafting.

```python
from aml_review import record_human_review, require_drafting_allowed

run_context.analysis = assessment
run_context.analysis_revision = 1
run_context.review_status = "PENDING_REVIEW"
run_context.review_history.clear()
record_human_review(
    run_context,
    reviewer_alias="synthetic-qualified-reviewer",
    decision="REJECT_DRAFTING",
    rationale="The information gaps require revision before drafting.",
)
try:
    require_drafting_allowed(run_context)
except RuntimeError as exc:
    print("PASS (rejected review blocks drafting):", exc)
else:
    raise AssertionError("A rejected review must block drafting")
```

```text
PASS (rejected review blocks drafting): The current analysis revision lacks qualified-human approval
```

The script adds a note about unverified sources of funds and calls `submit_revised_analysis`. In `review_history`, look for `REJECT_DRAFTING` on revision 1, `ANALYSIS_REVISED`, then `APPROVE_DRAFTING` on revision 2. The first decision remains in the history.

Both decisions use a hard-coded reviewer alias. The demo never waits for a human. In a real system, authenticate the reviewer, authorize access to the tenant and case, and persist the decision against the exact revision in an independently governed audit record. A concurrent service must create a separate context for every request and tenant.

## 7. Define the drafting agent only after approval

The example defines the drafting agent after the application gate. The agent can read the current approved analysis and source evidence. It has no tool for approval, state changes, or filing. With `--draft`, the script checks `require_drafting_allowed` again before starting a paid loop of up to eight turns. Evidence-tool exceptions propagate instead of becoming model-visible error outputs. Before storing a draft, application code verifies from the raw run-item payloads that every required evidence call produced an output, then checks the current case ID, evidence IDs, and disclaimer. Local negative tests cover a missing tool output and a mismatched case without making a model call. A qualified reviewer must still confirm that each narrative claim has support.

```text
PASS (raw run-item correlation)
PASS (wrong-case draft rejected): Draft validation failed: case identity
PASS (missing draft tool rejected): Draft validation failed: required tools completed
```

## 8. What this example establishes

- With explicit opt-in, the Agents SDK runs a bounded model and tool loop through Amazon Bedrock.
- The default offline fixture makes no AWS or model call and does not prove Agents SDK orchestration.
- A typed context scopes tools and workflow state to one request and tenant.
- Pydantic makes material findings structured, but correctness comes from deterministic support checks.
- Valid IDs and supported claims are tested separately.
- Rejected work remains rejected until a revised analysis receives an explicit re-review.
- Structured fields keep drafting authority false and the filing decision undetermined.
- Drafting is downstream of application-owned approval, and filing stays out of scope.

This example is a learning asset, not a production AML system. Real deployments need institution-approved policy, identity and authorization, protected data handling, durable workflow and audit records, evals reviewed by domain experts, monitoring, incident response, and legal and compliance review.

## References

- [OpenAI models in Amazon Bedrock](https://developers.openai.com/api/docs/guides/amazon-bedrock)
- [OpenAI Agents SDK guide](https://developers.openai.com/api/docs/guides/agents)
- [OpenAI Agents SDK for Python](https://github.com/openai/openai-agents-python)
- [Evaluate agent workflows](https://developers.openai.com/api/docs/guides/agent-evals)
- [GPT-5.6 Sol model documentation](https://developers.openai.com/api/docs/models/gpt-5.6-sol)
- [Amazon Bedrock GPT-5.6 Sol model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-sol.html)
- [FinCEN Suspicious Activity Reports](https://www.fincen.gov/suspicious-activity-reports-sars)

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/examples/partners/AWS/evidence_grounded_aml_agent_with_bedrock.ipynb).
