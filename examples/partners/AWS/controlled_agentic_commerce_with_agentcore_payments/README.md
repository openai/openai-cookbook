# Build an AI agent that can pay for APIs using AgentCore Payments

AI agents often need information from external services to complete a task. A procurement agent might check a supplier against a sanctions database, retrieve a current risk report, or use a paid search API. When those services charge for each request, the application needs clear rules for which purchases the agent can request and who approves the spending.

Agentic commerce describes workflows in which an agent can request a paid resource while application code retains authority over payment. Amazon Bedrock AgentCore Payments provides infrastructure for bounded payment sessions, and the OpenAI Agents SDK lets a model request an application-defined tool. The application checks the merchant, purpose, amount, and approval before a payment can occur.

Start with a local simulation of a supplier purchase. Then follow the same x402 exchange through the optional AWS testnet workflow. Both paths keep the decision to spend in the application.

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). The project supports Python 3.11 through 3.13. The first `uv run` resolves dependencies and creates the environment because this example has no committed lockfile. From the repository root, run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/partners/AWS/controlled_agentic_commerce_with_agentcore_payments/purchase.py).

```bash
cd examples/partners/AWS/controlled_agentic_commerce_with_agentcore_payments
uv run --python 3.12 --group dev python purchase.py
```

The scripted model makes one synthetic purchase. The application rejects a second request without approval and a fabricated receipt. No value moves and no credentials are required.

```text
{'model_turns': 2, 'tool_calls': ['x402_fetch'], 'merchant_requests': 2, 'synthetic_charges': 1, 'model_inference_calls': 0, 'aws_calls': 0, 'value_transferred': False}
```

Why two merchant requests for one charge? The first request returns an HTTP `402 Payment Required` challenge. The second presents proof of payment. Both happen inside one tool call, and the scripted model uses its second turn to summarize the report.

## Why agents need access to paid services

Consider a procurement agent reviewing a fictional supplier named Northstar Components. The agent has basic supplier information, but it needs a current risk report from a paid API before it can summarize potential concerns for a human reviewer.

The application approves that data provider, defines a supplier research purpose, and sets a maximum price for the report. It also records the human approval associated with the request. When the model decides that the report is useful, it requests the `x402_fetch` tool with the supplier report URL and the approved purpose.

The merchant returns an HTTP `402 Payment Required` challenge describing its payment terms. The application checks those terms against the approved merchant, amount, network, expiry, and budget. If the request passes, the application obtains a bounded payment proof, retrieves the report, and records a receipt and audit history. The agent then prepares its answer from the report and receipt evidence returned by the tool.

## Architecture and payment authority

The system separates four responsibilities:

1. **The AI agent** identifies when a paid service could help complete the user's request and calls the application-defined tool.
2. **The application** checks the merchant, purchase purpose, amount, approval, and spending limit before recording the receipt and audit history.
3. **AgentCore Payments** generates a payment proof within the limits of an approved payment session.
4. **The paid API** checks the payment proof and returns the requested content.

The local example simulates the AgentCore Payments step. The connected AWS workflow uses AgentCore Payments to generate the bounded proof.

The application is the boundary between the model and the payment infrastructure. The model receives the resource URL and research purpose, while approval records, spending limits, payment credentials, and audit state remain outside its control.

![An agent requests a paid supplier report through application controls and AgentCore Payments](../../../../images/partners/AWS/controlled-agentic-commerce-overview.png)

*The application controls approval and spending, while AgentCore Payments provides a bounded payment session for the connected AWS workflow.*

## 1. Set up the supplier research example

Open [purchase.py](purchase.py) to follow how the runner sets up the supplier, merchant and approval. The [application package](./src/agentic_commerce/) implements the policy checks and payment adapters. Both the agent and the direct Responses example use the same local merchant and payment policy.

## 2. Defining supplier requests and spending limits

The application needs to establish its payment rules before the model can request a tool. In this example, the supplier report costs 0.25 synthetic USDC. The application also defines the approved merchant, the permitted research purpose, a maximum amount for this purchase, and the total budget available to the agent run.

`ApprovalGrant` ties the purchase to a particular request ID and resource URL. Its expiry limits how long that authorization remains valid. The application supplies these values when it creates the tool. The model cannot change them.

In `purchase.py`, the local simulation’s grant expires after ten minutes.

```python
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from agentic_commerce.merchant import RESOURCE_URL
from agentic_commerce.models import ApprovalGrant

now = datetime.now(UTC)
approval = ApprovalGrant(
    approval_id="approval-cookbook-001",
    request_id="request-cookbook-001",
    resource_url=RESOURCE_URL,
    purpose="supplier_due_diligence",
    maximum_amount=Decimal("0.25"),
    approved_by="synthetic-cookbook-reviewer",
    approved_at=now,
    expires_at=now + timedelta(minutes=10),
)
```

### Who approves a purchase?

For amounts above `approval_threshold`, the policy engine denies the purchase
unless you supply an `ApprovalGrant` that matches the request ID, resource URL,
purpose, and currency. The grant must be valid at the time of authorization,
and the price must be at most `maximum_amount`. Other spending limits still apply.

The example uses unsigned grants. Anyone who can supply a matching grant can
set `approved_by`. In production, verify the grant and the approver's authority
through a trusted approval service before passing the grant to the policy
engine. If you can't verify approval, withhold the grant. The engine has no
unattended fallback. If each approval covers one charge, enforce single use
in your application and keep the same idempotency key for retries.

The managed testnet runner creates a five-minute grant locally after its
checks pass. It trusts `APPROVE_AGENTCORE_TESTNET_PURCHASE=1` as the operator's
confirmation. Leaving the gates enabled lets a later run create another grant
without a new prompt. Enable them for one reviewed run and disable them afterward.

## 3. Defining an agent tool for approved purchases

The `x402_fetch` function is the only payment-related tool available to the agent. The model can provide a resource URL and a business purpose, but the application supplies the request ID, idempotency key, spending policy, and approval grant.

Before starting a purchase, the tool consumes a one-use capability. That check prevents a model from issuing multiple economic requests during the same agent run. `application.purchase` then validates the merchant and payment challenge before producing a receipt.

`AgentPurchaseEvidence` returns only the report and receipt fields the model needs to prepare its answer. Wallet material, payment proof headers, and the complete application audit trail are kept out of the model context.

## 4. Running the x402 payment workflow

x402 uses the HTTP `402 Payment Required` response to communicate the terms of a paid request. When the application first requests the supplier report, the merchant returns a challenge with the amount, asset, network, recipient, and expiry.

The application checks those terms against its approved policy. If the merchant, price, request purpose, and human approval are valid, AgentCore Payments creates one bounded proof in the connected AWS workflow. The local example uses a synthetic proof to demonstrate the same sequence. The application retries the request with the proof, and the merchant returns the supplier report with HTTP `200`.

The reviewed sandbox challenge also includes the official x402 `bazaar`
discovery extension. The adapter accepts only its expected `info` and `schema`
objects, rejects unknown or malformed extensions, and never forwards discovery
metadata as payment authority.

The live adapter binds the exact resource, recipient, timeout or expiry,
asset, network, and amount before constructing provider input. Each request
also resolves and pins a validated public merchant address while preserving
TLS hostname verification. The economic tool consumes a one-shot application
capability before network or payment side effects. Proxy-based merchant
networking is not supported because it would break this DNS-to-connection
binding. The live readiness check fails closed when `HTTP_PROXY`,
`HTTPS_PROXY`, or `ALL_PROXY` variants are set. Use only a security-approved
direct network environment; do not bypass a required corporate proxy.

![The x402 request sequence between the agent, application, merchant, and AgentCore Payments](../../../../images/partners/AWS/controlled-agentic-commerce-x402-sequence.png)

*The merchant's 402 response supplies payment terms. Application approval occurs before a payment proof is requested.*

`Runner.run` executes the Agents SDK loop. The scripted model requests `x402_fetch` on its first turn and prepares a typed supplier summary after the tool returns. The application checks that summary against the purchase it actually recorded.

### Using the Responses API directly

The OpenAI Agents SDK coordinates the tool loop in the previous example, but the payment workflow does not require that orchestration layer. The Responses API can expose `x402_fetch` as a function, return the model's proposed arguments, and accept a `function_call_output` after the application handles the purchase.

The application still checks the merchant, purpose, approval, and spending limit before making a payment. AgentCore Payments remains responsible for generating the bounded proof in the connected AWS workflow. The direct example uses the same simulated merchant and payment processor as the local walkthrough.

This alternative calls a real Bedrock-hosted GPT-5.6 Sol model, so it runs only when `ALLOW_PAID_INFERENCE=1` and valid AWS credentials are configured. It does not enable a live payment or transfer funds.

On a successful run, the script makes two paid model calls. Set `AWS_REGION` (default `us-east-2`) and, if needed, `BEDROCK_AWS_PROFILE` for the authorized account. From the same directory, run the following command to opt in.

```bash
ALLOW_PAID_INFERENCE=1 uv run --python 3.12 python purchase.py --responses
```

## 5. Verifying the supplier report, receipt, and audit history

The model returns a structured supplier summary, but a valid schema only establishes that the response has the expected shape. The application still needs to check whether the reported receipt, amount, currency, and supplier details match the completed tool request.

The SDK run uses `validate_supplier_research_output` to compare the proposed summary with the purchase captured by the tool. Find `typed_agent_proposal` and `application_receipt` in the output. The receipt ID, amount (`0.25`) and currency (`USDC`) should match. The audit events should show `authorization_checked` before `payment_attempted` and `merchant_retry` before `content_returned`.

## 6. Checking rejected purchases and fabricated receipts

A useful payment example should show what happens when its controls reject a request. The first check submits another supplier report request without the required human approval. The application can inspect the merchant's challenge, but it must reject the purchase before creating another payment proof or charge.

The existing synthetic charge count should remain unchanged after the request is denied.

The second check changes the receipt identifier in an otherwise valid supplier summary. The output validator compares that response with the purchase observed by the application and rejects the mismatch.

This excerpt from `purchase.py` checks the copy against the purchase recorded in `run`.

```python
fabricated = run.output.model_copy(update={"receipt_id": "receipt-fabricated"})
try:
    validate_supplier_research_output(
        fabricated,
        PurchaseResultRecorder(results=[run.purchase]),
    )
except AgentResultInvalid as exc:
    negative_result = {"status": "REJECTED", "code": exc.code}
else:
    raise AssertionError("Fabricated output unexpectedly passed validation")
```

Look for both results at the end of the local run.

```text
{'status': 'DENIED', 'reason': 'human_approval_required', 'synthetic_charges': 1}
{'status': 'REJECTED', 'code': 'agent_output_mismatch'}
```

The count stays at one because the second request lacked approval. The fabricated receipt passes the shape check but fails the comparison with the recorded purchase.

### Run the tests

From the example directory, run the offline tests and Ruff checks.

```bash
uv run --python 3.12 --group dev pytest -q
uv run --python 3.12 --group dev ruff check src tests purchase.py
uv run --python 3.12 --group dev ruff format --check src tests purchase.py
```

The expected result is that all tests pass and Ruff reports no selected errors.

The negative suite covers missing or mismatched approval, disallowed
merchants, HTTP destinations, expired sessions and challenges, budget limits,
idempotency conflicts, malformed challenges, fabricated agent output, private
or changed DNS answers, unapproved recipients and timeouts, mainnet
configuration, unsanitized failures, and cleanup.

## 7. Connecting AgentCore Payments to the AWS testnet

The connected supplier research workflow uses a Bedrock-hosted OpenAI model, AgentCore Payments, and an approved x402 merchant on Base Sepolia. The application keeps the same merchant policy, spending approval, request identity, and receipt checks demonstrated in the local simulation. AgentCore Payments creates a short-lived session with its own maximum spending limit.

![Local supplier research and an AWS testnet request share the same application approval and spending controls](../../../../images/partners/AWS/controlled-agentic-commerce-local-and-testnet.png)

*The local simulation and AWS testnet workflow share the same application controls. AgentCore Payments provides bounded payment sessions in the connected environment.*

The original validation used `bedrock-agentcore==1.18.1` on August 10, 2026. The [project dependencies](https://github.com/openai/openai-cookbook/blob/main/examples/partners/AWS/controlled_agentic_commerce_with_agentcore_payments/pyproject.toml) now specify a newer SDK. Recheck the preview API and supported AWS Regions before a live run. This example covers testnet payments only.

Keep every live gate disabled until the merchant, amount, network, asset,
wallet provider, payment instrument, and short-lived session are reviewed.
Never put provider credentials, wallet secrets, payment proofs, session IDs,
or account identifiers in the example or repository. The example reads
configuration only from its process environment and never displays configured
values.

The public example does not collect payment-provider or wallet credentials.
Complete the one-time credential-provider, connector, payment-manager,
instrument, testnet-funding, and signing-permission steps outside the script by
using the current AgentCore console, CLI, or SDK. The executable example path
starts from those approved resources and covers their read-only verification,
the bounded session lifecycle, model inference, payment proof, merchant retry,
evidence checks, and cleanup.

The offline example path imports and runs on Windows. The optional live
session-administration path requires POSIX file locking and must be run from
macOS or Linux.

AgentCore Runtime is not used by this example. The example process remains the application runtime, and all live payment gates are disabled unless an operator explicitly enables them.

### Configure the testnet resources

1. Configure a supported testnet wallet connector outside the example, then
   create and fund one dedicated Base Sepolia instrument for a synthetic user.
   Enable the provider's project-level delegated-signing setting and complete
   the separate per-wallet grant for the exact wallet linked to the instrument.
   Confirm the grant is active and has not expired; selecting or granting a
   different wallet is not sufficient.
2. Configure AWS profiles for the three responsibilities:
   `BEDROCK_AWS_PROFILE` invokes the model,
   `AGENTCORE_SESSION_AWS_PROFILE` creates and deletes bounded sessions, and
   `AGENTCORE_RUNTIME_AWS_PROFILE` processes payments. The model and session
   profiles may use the same approved developer identity for this local test,
   but the payment-execution profile must be separate.
3. Copy `.env.example` to an ignored local configuration source and supply the
   reviewed resource, merchant recipient, connector, instrument, user,
   manager, asset, challenge timeout, and idempotency values.
   Keep `PAYMENT_SESSION_ID` empty. The managed runner injects it privately.
   Install the live-only SDK with
   `uv sync --extra agentcore --group dev`.

### Checking testnet readiness before network calls

From the example directory, run the local configuration check on its own. Keep `--check` in the command to prevent a live run. Leave all payment gates disabled for the first run.

```bash
uv run --python 3.12 --extra agentcore agentic-commerce-agentcore-e2e --check
```

Expect exit code `2` with the default settings. These fields come from the JSON report.

```json
{
  "live_calls": 0,
  "result": "NOT_READY",
  "value_transferred": false
}
```

Read `missing_opt_ins` and the configuration checks before proceeding. The check looks for separate AWS profiles, a finite session budget, compatible proxy settings and no outstanding session in local state. A `READY` result (exit code `0`) only verifies local configuration. The check never contacts AWS, the model, merchant or wallet.

Run the deterministic budget check from this directory. It must pass without AWS, merchant, wallet or payment calls.

```bash
uv run --group dev pytest -q tests/test_agentcore_payments.py -k insufficient_session_budget
```

### Inspecting the payment instrument and network

After you configure the testnet resources, enable only the read-only gate for this command. It contacts AWS using the configured profile.

```bash
ALLOW_AGENTCORE_READ_ONLY=1 uv run --python 3.12 --extra agentcore agentic-commerce-agentcore-infrastructure
```

These two read-only AWS calls inspect the configured payment instrument without creating a session. The instrument must be `ACTIVE`, use the `ETHEREUM` wallet network, and report the exact `BASE_SEPOLIA` and `USDC` balance scope.

A missing gate returns `SKIPPED`. A network or asset mismatch returns `NOT_READY`. These checks do not expose a balance amount, generate a payment proof, contact the merchant, or transfer value.

### Running one approved testnet transaction

An operator can enable the managed testnet run only after checking the approved merchant, recipient, asset, amount, wallet, and short-lived session configuration. The workflow requires all five explicit gates: `RUN_AGENTCORE_E2E`, `ALLOW_AGENTCORE_SESSION_ADMIN`, `ALLOW_PAID_INFERENCE`, `ALLOW_AGENTCORE_TESTNET`, and `APPROVE_AGENTCORE_TESTNET_PURCHASE`.

The combined execution path checks those gates again before starting model inference or payment activity. It creates one bounded session, sends the agent's request through the application policy, requests an AgentCore payment proof, and retries the approved merchant once.

After reviewing the configuration, enable the five gates for one run only. The `--testnet` flag runs the readiness and instrument checks before calling `run_managed_e2e`. It can create a real payment session, incur charges and send a testnet transaction. The session lasts 15 minutes and is capped at the approved request amount.

```bash
uv run --python 3.12 --extra agentcore python purchase.py --testnet
```

Disable the read-only gate and all five transaction gates immediately afterward, even if the run fails. Confirm `result=PASSED`, `model_run_completed=true`, `agentcore_payment_path_completed=true`, `merchant_paid_retry_completed=true`, `status_code=200`, `payment_attempts=1` and `session_cleanup=DELETED`.

Session creation is serialized. If local session persistence fails, the application attempts compensating cleanup. A successful or failed managed run also attempts to delete the session in `finally`.

If cleanup reports `FAILED`, do not rerun the purchase. Use the distinct
session-administration role to delete the recorded session first.

```bash
uv run --extra agentcore agentic-commerce-agentcore-session delete
```

### Interpreting payment and settlement evidence

The managed result records whether the model completed its tool call, AgentCore Payments produced the payment proof, the merchant returned HTTP `200`, and the temporary session was deleted. The application hashes the original HTTP response bytes and keeps provider credentials, payment headers, and internal identifiers out of the report.

Merchant acceptance establishes that the paid request completed. Independent settlement and transaction finality require separate evidence. The example therefore reports `settlement_verified=false`.

On August 10, 2026, revision `6871ce4` completed one separately approved,
bounded Base Sepolia testnet run. GPT-5.6 Sol completed the one-tool loop,
AgentCore Payments generated the proof used by the adapter, the allowlisted
merchant accepted one paid retry with HTTP `200`, the temporary session was
deleted, and the instrument balance decreased by exactly `0.002` test USDC.
The validated provider path used AgentCore Payments with a Coinbase CDP
testnet connector and embedded wallet. Coinbase credentials and wallet setup
remained outside the example and were not displayed or stored by the example.
This evidence does not independently verify on-chain settlement or finality.

### Optional CloudWatch lifecycle evidence

Before a live smoke test, configure
[AgentCore Payments log delivery](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/payments-observability.html)
to a short-retention CloudWatch log group. If `ProcessPayment` fails, the CLI
report includes only a sanitized stage, category, AWS error code, and HTTP
status when available. It never prints provider messages, request IDs, payment
identifiers, wallet data, or proof headers. Use the corresponding CloudWatch
event for detailed diagnosis, and do not rerun until the failure is understood.
If the log delivery exists only for this validation, delete the delivery,
destination, source, and log group after the review.

Lifecycle events can help confirm session creation, payment processing, and session deletion. They do not independently establish the payment amount, blockchain settlement, transaction finality, or production readiness.

## Applying the payment workflow to other services

The same structure can support other paid data sources, including premium search, sanctions screening, market data, or supplier verification. Each integration should define its approved merchants, permitted purposes, maximum amount, approval requirements, and session duration before the agent can request a purchase.

The model chooses when a paid tool might help complete the user's task. Application code determines whether that request is authorized, records the resulting transaction evidence, and checks the model's final response against the actual tool result. AgentCore Payments provides an additional spending boundary when the workflow is connected to an approved AWS testnet session.

## References

- [Payment instruments](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/payments-create-instrument.html)

- [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/)
- [Use OpenAI models through Amazon Bedrock](https://developers.openai.com/api/docs/guides/amazon-bedrock)
- [AWS announcement: Agents that transact](https://aws.amazon.com/blogs/machine-learning/agents-that-transact-introducing-amazon-bedrock-agentcore-payments-built-with-coinbase-and-stripe/)
- [How AgentCore Payments works](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/payments-how-it-works.html)
- [AgentCore Payments prerequisites](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/payments-prerequisites.html)
- [Create bounded payment sessions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/payments-create-session.html)
- [Separate payment IAM roles](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/payments-iam-roles.html)

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/examples/partners/AWS/controlled_agentic_commerce_with_agentcore_payments/controlled_agentic_commerce.ipynb).
