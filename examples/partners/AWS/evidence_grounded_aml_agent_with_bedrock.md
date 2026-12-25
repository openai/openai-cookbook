# AML Analysis with the Agents SDK on Amazon Bedrock

This example demonstrates one synthetic anti-money-laundering (AML) analysis with the OpenAI Agents SDK and GPT-5.6 Sol on Amazon Bedrock. The default path uses a deterministic offline assessment so a top-to-bottom run makes no model call. An explicit opt-in runs the agent with read-only tools. Both paths validate material claims against deterministic calculations.

An alert starts an investigation. It does not prove wrongdoing. The model proposes an assessment. Application code verifies the structured claims and controls workflow state. A qualified human decides whether optional drafting may begin. All data is synthetic. Nothing here files a Suspicious Activity Report (SAR) or implements production compliance policy.

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/partners/AWS/aml_review.py).

```bash
cd examples/partners/AWS
uv run --python 3.12 --with-requirements aml-requirements.txt aml_review.py
```

The default run uses a synthetic case. Look for PASS messages for the rejected evidence, the review decision and the wrong-case draft. It needs no credentials.

## Workflow boundaries

The example keeps deterministic evidence, model proposals, application controls, and human authority in separate boundaries.

![Four boundaries for the regulated-investigation workflow](../../../images/partners/AWS/evidence-grounded-four-boundaries.png)

## Optional Bedrock analysis and drafting

With authorized AWS credentials, choose a region and model with `AWS_REGION` and `BEDROCK_MODEL`. The defaults are `us-east-2` and `openai.gpt-5.6-sol`. The script checks model visibility first. These options send the synthetic case to Bedrock and incur inference charges. Add either flag independently or use both.

```bash
uv run --python 3.12 --with-requirements aml-requirements.txt aml_review.py --analysis --draft
```

## 1. Load the synthetic case

The case has three same-day cash credits followed by an outbound wire. A factory creates a fresh typed case for each application context. The amounts make the calculations easy to reproduce; they are demonstration rules, not regulatory thresholds.

## 2. Define the output and evidence tools

The output schema makes the material claims machine-checkable. Each finding carries its evidence IDs and computed values. The validator recomputes those values because a valid transaction ID alone does not prove support.

A typed `InvestigationContext` scopes one tenant, case, analysis, and review history. Each request creates its own context instance, passes it through `Runner.run(..., context=...)`, and lets tools access it through `RunContextWrapper`. The context is not itself model input; each read-only tool controls which fields it returns.

Two tools return source facts, and one applies transparent demo checks. The checks identify signals for investigation, not intent, wrongdoing, or a filing requirement.

## 3. Run the analysis agent

The instructions require all three tools and a typed result. With `--analysis`, `Runner.run` manages the paid model and tool loop. The default path uses a labeled deterministic fixture with simulated tool-call evidence so the remaining validation and review step run without AWS credentials or paid inference. The fixture does not prove Agents SDK orchestration.

## 4. Validate support, not just citation syntax

The validator performs three distinct checks:

1. **Citation validity:** every evidence ID exists in this case.
2. **Claim support:** each finding type uses the exact transactions and computed values returned by deterministic application code.
3. **Structured authority:** `drafting_authorized` must remain `false`, and `filing_decision` must remain `NOT_DETERMINED`.

The schema prevents the model from granting drafting authority or making a filing decision through those structured fields. The validator does not classify every possible free-form paraphrase. A qualified reviewer still evaluates the narrative, information gaps, relevance, and disposition. Production systems should add expert-reviewed datasets, trace grading, adversarial cases, and policy-specific tests.

## 5. Exercise negative cases

These local tests demonstrate failure behavior without additional model calls. A fabricated amount can use real transaction IDs and still be unsupported. Invalid IDs, a missing tool call, a structured authority claim, and a rejected review are separate failure modes.

## 6. Preserve rejection and require explicit re-review

The application now owns the approval boundary. It first stores the validated assessment, records a rejection, and proves drafting remains blocked. A revised assessment is then submitted as a new revision and reviewed again. The original rejection stays in `review_history`; it is never reset or overwritten.

The synthetic reviewer alias and typed context keep the example visible in one example. A concurrent service must create a separate context for every request and tenant. Production systems must derive reviewer identity from authentication, authorize the case and operation, persist revisions and decisions durably, and maintain an independently governed audit record.

## 7. Define the drafting agent only after approval

The example defines the drafting agent after the application gate. The agent can read the current approved analysis and source evidence. It has no tool for approval, state changes, or filing. Running it is optional and adds one paid inference call. Add `--draft` to the command. Evidence-tool exceptions propagate instead of becoming model-visible error outputs. Before storing a draft, application code verifies from the raw run-item payloads that every required evidence call produced an output, then checks the current case ID, evidence IDs, and disclaimer. Local negative tests cover a missing tool output and a mismatched case without making a model call. A qualified reviewer must still confirm that each narrative claim has support.

## 8. What this example establishes

- With explicit opt-in, the Agents SDK runs a bounded model and tool loop through Amazon Bedrock.
- The default offline fixture makes no AWS or model call and does not prove Agents SDK orchestration.
- A typed context scopes tools and workflow state to one request and tenant.
- Pydantic makes material findings structured, but correctness comes from deterministic support checks.
- Valid IDs and supported claims are tested separately.
- Rejected work remains rejected until a revised analysis receives an explicit re-review.
- Structured fields keep drafting authority false and the filing decision undetermined.
- Drafting is downstream of application-owned approval, and filing stays out of scope.

This example is a learning asset, not a production AML system. Real deployments need institution-approved policy, identity and authorization, protected data handling, durable workflow and audit records, evals reviewed by domain experts, monitoring, incident response, and legal and compliance review. A separate companion document should cover AgentCore deployment and full AWS infrastructure.

## References

- [OpenAI models in Amazon Bedrock](https://developers.openai.com/api/docs/guides/amazon-bedrock)
- [OpenAI Agents SDK guide](https://developers.openai.com/api/docs/guides/agents)
- [OpenAI Agents SDK for Python](https://github.com/openai/openai-agents-python)
- [Evaluate agent workflows](https://developers.openai.com/api/docs/guides/agent-evals)
- [GPT-5.6 Sol model documentation](https://developers.openai.com/api/docs/models/gpt-5.6-sol)
- [Amazon Bedrock GPT-5.6 Sol model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-sol.html)
- [FinCEN Suspicious Activity Reports](https://www.fincen.gov/suspicious-activity-reports-sars)

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/examples/partners/AWS/evidence_grounded_aml_agent_with_bedrock.ipynb).
