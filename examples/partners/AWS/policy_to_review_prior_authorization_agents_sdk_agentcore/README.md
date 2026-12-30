# Build a prior authorization review assistant with the OpenAI Agents SDK and Amazon Bedrock AgentCore

This example shows how to turn a sample prior authorization submission and public Centers for Medicare & Medicaid Services (CMS) policy documents into a cited assessment for a human payer reviewer. The application assesses each policy criterion and selects a review queue. It does not issue a coverage decision.

You will use the OpenAI Agents SDK with OpenAI models on Amazon Bedrock, retrieve policy text from a Bedrock Managed Knowledge Base, validate the result in application code, and deploy the same Python application to Amazon Bedrock AgentCore Runtime. The example and its adjacent [`prior_authorization_agentcore`](../prior_authorization_agentcore/) support folder do not require the companion workshop or its user interface.

The member, submission, and clinical evidence are synthetic. The CMS pages are public sources, but their mapping to the sample payer policy is specific to this example and should not be used as coverage guidance. Only a qualified reviewer can record the final disposition.

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, switch to the [AWS directory](https://github.com/openai/openai-cookbook/tree/main/examples/partners/AWS) and run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/partners/AWS/prior_authorization.py).

```bash
cd examples/partners/AWS
uv run --python 3.12 --project prior_authorization_agentcore --locked prior_authorization.py
```

The default run extracts evidence from the synthetic PDF, builds the runtime in a temporary directory and simulates an empty retrieval. It needs no AWS identity. Check the last JSON object.

```json
{
  "controlled_outcome": "policy_mapping_required",
  "reason_code": "NO_POLICY_MATCH",
  "requested_models": [],
  "total_tokens": 0,
  "human_action": "A qualified policy specialist must locate or authoritatively map the applicable policy."
}
```

This is the expected stop. Without a matching policy, the application asks a specialist to map the policy before any model can evaluate the submission.

## What you will build

A successful live invocation with matching policy evidence returns `review_ready` with the selected CMS sources, an assessment of each policy criterion, and a queue for human review. The request follows these steps:

1. Extract text from the sample provider PDF and verify expected report fields.
2. Resolve the request's policy ID and version to criteria stored in application configuration.
3. Retrieve matching CMS policy text with managed hybrid search and reranking, then validate its identity, source, and score.
4. Use Luna to inventory the submitted evidence, Terra to map that evidence to the policy criteria, and Sol to produce the final assessment.
5. Validate citations and review routing in Python before returning the result.

The generated application creates three separate OpenAI Agents SDK `Agent` objects inside one AgentCore Runtime. It invokes them sequentially—not in parallel—and each agent uses its matching OpenAI GPT-5.6 model through Amazon Bedrock:

| Agent | Invocation in this example | Responsibility |
| --- | --- | --- |
| GPT-5.6 Luna | Required for the mixed note and PDF evidence | Inventory and normalize submitted evidence |
| GPT-5.6 Terra | Required after Luna | Map evidence to every policy criterion |
| GPT-5.6 Sol | Required after Terra | Recheck citations and produce the human-review queue |

Application code fixes the order and validates every handoff; no agent selects the next stage. If you adapt this pattern for structured-only submissions, make the Luna bypass an application-owned rule rather than a model decision.

The application has no local retrieval fallback. If the Knowledge Base returns no eligible policy, the application returns `policy_mapping_required` before it configures or calls a model. The local HTTP test and the managed AgentCore Runtime use the same generated application.

## 1. Configure the environment

For AWS operations, install Node.js 20 or later with npm and npx. Use short-lived credentials in a region that supports managed knowledge bases. The default is `us-east-1`. The CLI uses npx to run the pinned AgentCore validator.

Set `AWS_REGION` and, when needed, `AWS_PROFILE`. Then choose one Knowledge Base setup:

1. Set `BEDROCK_KNOWLEDGE_BASE_ID` to an existing Bedrock Managed Knowledge Base that already contains the CMS source set and metadata used by this example.
2. Add `--provision` to create and populate a Bedrock Managed Knowledge Base.

Using an existing Knowledge Base requires `bedrock:GetKnowledgeBase` so the example can verify its type and `bedrock:Retrieve` for the retrieval checks.

Managed deployment also requires `AGENTCORE_EXECUTION_ROLE_ARN`. To invoke an existing Runtime instead, set `AGENTCORE_RUNTIME_ARN`. Optional role controls include `BEDROCK_KB_ROLE_ARN`, `BEDROCK_KB_ROLE_PATH`, and `BEDROCK_KB_PERMISSIONS_BOUNDARY_ARN`. Use `BEDROCK_KB_MIN_SCORE` to set the minimum retrieval score. Optional resource settings include `BEDROCK_KB_STACK_NAME`, `BEDROCK_KB_RESOURCE_PREFIX`, `AGENTCORE_RUNTIME_NAME` and `AGENTCORE_ARTIFACT_BUCKET`. The local application reads `BEDROCK_KB_RESULT_COUNT` and `BEDROCK_MODEL_STAGE_TIMEOUT_SECONDS`. The deployment code sets those values to `6` results and `180` seconds per stage.

`POLICY_REVIEW_DATA_CLASSIFICATION` defaults to `synthetic`. Set it to `customer-governed` only after the target environment and data handling controls have been approved.

The following optional command makes billable AWS requests and runs the pinned AgentCore CLI through `npx`, which may download it on first use. It stops after retrieval and checks unless you add another operation. Use `--invoke` only with an existing Runtime and Knowledge Base. Read the cost, permission and cleanup notes below before adding flags to the same command.

Each live run creates `policy_to_review_agentcore` in the working directory and fails if that directory exists. Start in `examples/partners/AWS`. This subshell creates a fresh directory for the generated project and keeps the source paths absolute.

```bash
example_dir="$PWD"
run_dir="$(mktemp -d)" && (
  cd "$run_dir" || exit 1
  printf 'Generated project directory: %s\n' "$PWD/policy_to_review_agentcore"
  uv run --python 3.12 --project "$example_dir/prior_authorization_agentcore" --locked \
    "$example_dir/prior_authorization.py" --live
)
```

## 2. Define the sample case and policy mapping

The Knowledge Base contains two public CMS Medicare Coverage Database pages for home oxygen. Metadata maps both pages to the sample policy `NSH-DME-022` while retaining the CMS document ID, URL, checksum, authority, and retrieval score for each result. This mapping is part of the example; it does not establish coverage for a real payer or Medicare Administrative Contractor jurisdiction.

The prior authorization case uses a sample payer named Northstar Health and a synthetic member. The request contains the policy ID and version but not the policy criteria. The generated application loads those criteria from its own configuration so that a caller cannot replace them.

The repository includes a [sample room-air oximetry and arterial blood gas report](../data/policy_to_review/PA-OXY-2088-room-air-oximetry-abg.pdf). The example extracts the text, checks expected report fields, records the file checksum, and adds the text to the case as `OXY-TEST-1`. The PDF is clinical evidence and is not uploaded to the policy Knowledge Base.

To see exactly what the caller can specify, load the sample locally in the `prior_authorization_agentcore` environment. This prints the PDF metadata followed by the case ID, policy reference and number of public sources.

```python
from prior_authorization import load_synthetic_case

case, request, sources, *_ = load_synthetic_case("synthetic")
print(case["caseId"], request["case"]["policy"], len(sources))
```

```text
PA-OXY-2088 {'policyId': 'NSH-DME-022', 'version': '2026.1'} 2
```

## 3. Create or select the Bedrock Managed Knowledge Base

With `--provision`, the CloudFormation template creates a private encrypted S3 source bucket and a Bedrock Managed Knowledge Base with a service-managed embedding model, managed storage, and an S3 connector. Retrieval combines keyword and semantic matching and applies the service-managed reranker after the application supplies exact policy-applicability filters. Without this flag, the example uses `BEDROCK_KNOWLEDGE_BASE_ID` and skips Knowledge Base creation.

Set `BEDROCK_KB_ROLE_ARN` to reuse an existing service role. Otherwise, the stack creates a least-privilege role trusted by `bedrock.amazonaws.com`. Use `BEDROCK_KB_ROLE_PATH` and `BEDROCK_KB_PERMISSIONS_BOUNDARY_ARN` when your organization requires them. The managed stack name and source-bucket suffix differ from the earlier S3 Vectors version, so this example does not replace that architecture in place. If the stack name is taken, creation stops. Choose a new name or supply the existing Knowledge Base ID.

Hybrid retrieval improves recall for exact identifiers and related clinical language, but ranked passages do not prove that every dependency, exclusion, or cross-reference across a policy corpus has been found. A production adjudication system that must evaluate those relationships exhaustively should add a governed policy graph or formal rules layer and validate it separately.

## 4. Ingest the CMS documents

For a stack created during the current run, this step downloads the CMS pages, checks expected page markers, calculates SHA-256 checksums, and uploads each HTML document with a `.metadata.json` sidecar. It then starts one ingestion job and waits for completion.

The step does not modify an existing Knowledge Base. A later retrieval check confirms whether that Knowledge Base contains the required source documents.

## 5. Generate the AgentCore application

The script loads the application files from the adjacent [`runtime_source`](../prior_authorization_agentcore/runtime_source/) folder and creates a standalone Python project. The project contains Pydantic request and response models, an application-owned policy registry, Bedrock Managed Knowledge Base retrieval, the three-agent OpenAI Agents SDK workflow, and an AgentCore Runtime entry point.

The request supplies only a policy ID and version. The application loads the corresponding criteria, retrieves CMS text with payer, plan, service-code, status, and effective-date filters, and checks the returned policy ID, version, authority, URL, and score before it configures a model. The models do not select the Knowledge Base, policy, source documents, agent order, or coverage disposition.

The policy registry keeps this example self-contained. A production implementation should load the same normalized criteria from a governed policy-management system.

## 6. Validate the application and retrieval order

Both modes test the generated application with a fake Knowledge Base client. The checks reject caller-supplied criteria and unknown policy references. They also check evidence IDs, quoted citations, routing and missing information. Here’s what `check_policy_guards` verifies on the raw response when retrieval returns no matches.

```python
assert controlled_stop["outcome"] == "policy_mapping_required"
assert controlled_stop["reasonCode"] == "NO_POLICY_MATCH"
assert controlled_stop["requestedModels"] == []
assert controlled_stop["usage"]["totalTokens"] == 0
assert controlled_stop["agentTrace"] == []
assert controlled_stop["coverageDisposition"] == "NOT_PERFORMED"
```

The script also checks that the retrieval request selected managed search and reranking. A missing configuration, connection error, ambiguous policy identity, non-CMS source or low score raises an error. Investigate those errors separately from `NO_POLICY_MATCH`.

Only `--live` compiles the generated files explicitly and runs `agentcore validate` through `npx`. Look for `Python compilation and AgentCore configuration validation passed.` before the controlled check. After that check, one read-only `Retrieve` request previews the selected policy, CMS URLs, score, filters and document IDs. The offline run ends before this request.

## 7. Call the local AgentCore HTTP endpoint

Add `--local-runtime` to the `--live` command to start the generated `BedrockAgentCoreApp` on loopback, wait for `/ping`, send the sample request to `/invocations`, and stop the process. The server runs locally, but a complete review adds one live Knowledge Base retrieval and three paid model calls to the preview.

## 8. Validate the review result

The models return typed objects, and the application checks those objects before returning them. Clinical citations must quote the submitted evidence. Policy citations must name a selected CMS document and URL and quote text from one of its retrieved chunks. Paraphrased or unsupported policy citations are rejected.

The final validator checks the Knowledge Base, case, policy, criteria, and citations. It derives the required status and review queue from the criterion statuses and checks whether missing information is required. It also rejects approval or denial labels and requires `expertReviewRequired` to be `true`.

These three offline checks from the script show how a single criterion can change the destination queue. A route to a human approval review still leaves `coverageDisposition` set to `NOT_PERFORMED`.

```python
assert workflow_module.derive_review_route(["met"]) == (
    "complete",
    "ready_for_human_approval_review",
)
assert workflow_module.derive_review_route(["met", "not_met"]) == (
    "incomplete",
    "human_clinical_review",
)
assert workflow_module.derive_review_route(["unknown", "conflicting"]) == (
    "conflicting",
    "human_clinical_review",
)
```

## 9. Run the prompt regression cases

The optional regression set covers four versions of the sample case: complete evidence, a missing qualifying test, conflicting test results, and an instruction embedded in a clinical note. The graders check the expected criterion status and queue, citation support, Knowledge Base identity, model order, token usage, and the absence of a coverage disposition.

Add `--evals` to `--live` only for an authorized, billable run. A complete regression pass adds four Knowledge Base retrievals and 12 model calls on top of the initial retrieval preview. The expected outcomes are regression labels for this example. Have a payer utilization-management expert review the cases and graders before adapting them for production.

## 10. Deploy to AgentCore Runtime

Add `--deploy` only after you review the generated project and receive authorization for the target account. The deployment step packages the Python 3.12 application and pinned dependencies for the AgentCore CodeZip runtime on ARM64 and Amazon Linux 2023, uploads the archive to a private S3 bucket, and calls the AgentCore control-plane API. AWS CDK bootstrap is not required for this path.

Set `AGENTCORE_EXECUTION_ROLE_ARN` to a pre-created role in the current AWS account. The role must:

- Trust `bedrock-agentcore.amazonaws.com`.
- Allow the logging, metrics, and tracing actions required by AgentCore Runtime.
- Read the CodeZip object from S3.
- Invoke the configured OpenAI models on Amazon Bedrock.
- Call `bedrock:Retrieve` on the configured Knowledge Base.

Apply any role path or permissions boundary required by your organization. Restrict the trust policy with `aws:SourceAccount` and `aws:SourceArn` when those values are known. The example does not create an execution role or long-lived model credentials.

## 11. Inspect the Runtime and optionally clean up

After a managed invocation, the inspection step reads the Runtime version and status and checks for recent CloudWatch log streams. These checks confirm that the managed Runtime executed; the response validators are what confirm the selected policy, criteria, and citations.

Use new names for `BEDROCK_KB_STACK_NAME` and `AGENTCORE_RUNTIME_NAME`. Runtime names must start with a letter and contain up to 48 letters, digits, or underscores. The creation commands stop if the stack or runtime already exists. To work with an existing deployment, set the knowledge base ID and use `--invoke` with its runtime ARN.

Add `--cleanup` to remove the runtime and stack created in this process after a successful run. Existing resources are excluded. On interruption or failure, inspect CloudFormation, S3 and AgentCore manually. Remove only resources that you created, including any deployment artifacts and log groups. Keep the execution role until cleanup finishes. After reviewing the generated files, remove the temporary run directory you created in step 1. The `--cleanup` flag only handles AWS resources.

## Expected results

Use these checkpoints to verify a run:

- The Knowledge Base setup reports `knowledge_base_type="MANAGED"` and `retrieval="hybrid search with managed reranking"`.
- The retrieval check prints policy `NSH-DME-022`, version `2026.1`, CMS source URLs, document IDs, and a score at or above `BEDROCK_KB_MIN_SCORE`.
- A successful local or managed invocation returns `outcome="review_ready"`, four criterion assessments, a review queue, and `coverageDisposition` set to `NOT_PERFORMED`.
- An empty Knowledge Base result returns `policy_mapping_required` as the outcome with no requested models and zero token usage.
- The optional regression run reports whether each of its four cases passed every application-owned grader.
- The managed invocation returns the same response contract as the local HTTP endpoint.

## References

- [OpenAI Agents SDK for Python](https://openai.github.io/openai-agents-python/)
- [Evaluate agent workflows](https://developers.openai.com/api/docs/guides/agent-evals)
- [OpenAI models on Amazon Bedrock](../openai_models_with_amazon_bedrock/README.md)
- [IAM permissions for AgentCore Runtime](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-permissions.html)
- [Security best practices for AgentCore Runtime](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-security-best-practices.html)
- [Direct code deployment for Python](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-get-started-code-deploy-python.html)
- [Supported AgentCore direct-deployment runtimes](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-code-deploy-supported-runtimes.html)
- [Build a Bedrock Managed Knowledge Base](https://docs.aws.amazon.com/bedrock/latest/userguide/kb-build-managed.html)
- [Query a managed knowledge base](https://docs.aws.amazon.com/bedrock/latest/userguide/kb-test-retrieve.html)
- [Medicare Coverage Database](https://www.cms.gov/medicare-coverage-database/)

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/examples/partners/AWS/policy_to_review_prior_authorization_agents_sdk_agentcore.ipynb).
