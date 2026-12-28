# Build an AI agent that can pay for APIs using AgentCore Payments

A procurement agent needs a risk report on Northstar Components. The fictional supplier’s report costs 0.25 USDC. Who can authorize the purchase, and how do you know the agent reported the right price?

Use the OpenAI Agents SDK to let the agent request a report through `x402_fetch`. Your application checks the merchant, purpose, amount and approval before paying, then verifies the agent’s answer against the receipt. Start with a local merchant and simulated payments. The optional AWS workflow uses Amazon Bedrock AgentCore Payments on Base Sepolia.

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/partners/AWS/controlled_agentic_commerce_with_agentcore_payments/purchase.py).

```bash
cd examples/partners/AWS/controlled_agentic_commerce_with_agentcore_payments
uv run --python 3.12 --group dev python purchase.py
uv run --python 3.12 --group dev pytest -q
```

The local run needs no credentials. Look for these counts in the output.

```text
{'model_turns': 2, 'tool_calls': ['x402_fetch'], 'merchant_requests': 2, 'synthetic_charges': 1, 'model_inference_calls': 0, 'aws_calls': 0, 'value_transferred': False}
```

Why two merchant requests for one charge? The first request returns an HTTP `402 Payment Required` challenge. The second presents proof of payment. Both happen inside one tool call, and the scripted model uses its second turn to summarize the report.

## Agentic commerce and payment authority

Four components handle a purchase.

1. **The AI agent** identifies when a paid service could help complete the user's request and calls the application-defined tool.
2. **The application** checks the merchant, purchase purpose, amount, approval, and spending limit before recording the receipt and audit history.
3. **AgentCore Payments** generates a payment proof within the limits of an approved payment session.
4. **The paid API** checks the payment proof and returns the requested content.

The local example simulates the AgentCore Payments step. The connected AWS workflow uses AgentCore Payments to generate the bounded proof.

The model receives the resource URL and research purpose. The application controls approval records, spending limits, payment credentials and the audit log.

![An agent requests a paid supplier report through application controls and AgentCore Payments](../../../../images/partners/AWS/controlled-agentic-commerce-overview.png)

*The application controls approval and spending, while AgentCore Payments provides a bounded payment session for the connected AWS workflow.*

## 1. Set up the supplier research example

The [project README](README.md) describes the package layout, policy checks, approval gates and cleanup procedure. Both the agent and the direct Responses example use the same local merchant and payment policy.

## 2. Define supplier requests and spending limits

The application creates this synthetic grant before the model runs. The grant covers one request, one URL and one purpose for ten minutes. The run budget still applies even if the grant permits a larger amount.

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

## 3. Define an agent tool for approved purchases

The `x402_fetch` function is the only payment-related tool available to the agent. The model can provide a resource URL and a business purpose, but the application supplies the request ID, idempotency key, spending policy, and approval grant.

Before starting a purchase, the tool consumes a one-use capability. That check prevents a model from issuing multiple economic requests during the same agent run. `application.purchase` then validates the merchant and payment challenge before producing a receipt.

`AgentPurchaseEvidence` returns only the report and receipt fields the model needs to prepare its answer. Wallet material, payment proof headers, and the complete application audit trail are kept out of the model context.

## 4. Run the x402 payment workflow

x402 uses the HTTP `402 Payment Required` response to communicate the terms of a paid request. When the application first requests the supplier report, the merchant returns a challenge with the amount, asset, network, recipient, and expiry.

The application checks those terms against its approved policy. If the merchant, price, request purpose, and human approval are valid, AgentCore Payments creates one bounded proof in the connected AWS workflow. The local example uses a synthetic proof to demonstrate the same sequence. The application retries the request with the proof, and the merchant returns the supplier report with HTTP `200`.

![The x402 request sequence between the agent, application, merchant, and AgentCore Payments](../../../../images/partners/AWS/controlled-agentic-commerce-x402-sequence.png)

*The merchant's 402 response supplies payment terms. Application approval occurs before a payment proof is requested.*

`Runner.run` executes the Agents SDK loop. The scripted model requests `x402_fetch` on its first turn and prepares a typed supplier summary after the tool returns. The application checks that summary against the purchase it actually recorded.

### Using the Responses API directly

The optional `--responses` path exposes the same two arguments, `resource_url` and `purpose`, as a function. The application handles the model’s request and returns a `function_call_output` with the matching call ID. The second model response supplies the summary.

This path makes two paid Bedrock calls on a successful run. The merchant and payment processor remain local. Configure AWS credentials with model access before running this command from the example directory.

```bash
ALLOW_PAID_INFERENCE=1 uv run --python 3.12 python purchase.py --responses
```

## 5. Verify the supplier report, receipt, and audit history

The SDK run uses `validate_supplier_research_output` to compare the proposed summary with the purchase captured by the tool. Find `typed_agent_proposal` and `application_receipt` in the output. The receipt ID, amount (`0.25`) and currency (`USDC`) should match. The audit events should show `authorization_checked` before `payment_attempted` and `merchant_retry` before `content_returned`.

## 6. Check rejected purchases and fabricated receipts

First, the script calls `application.purchase(blocked_request, approval=None)` with a new request ID. Then it copies the approved result and changes only its receipt ID. This excerpt shows how to test the second failure without making another purchase.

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

## 7. Connect AgentCore Payments to the AWS testnet

The connected supplier research workflow uses a Bedrock-hosted OpenAI model, AgentCore Payments, and an approved x402 merchant on Base Sepolia. The application keeps the same merchant policy, spending approval, request identity, and receipt checks demonstrated in the local simulation. AgentCore Payments creates a short-lived session with its own maximum spending limit.

![Local supplier research and an AWS testnet request share the same application approval and spending controls](../../../../images/partners/AWS/controlled-agentic-commerce-local-and-testnet.png)

*The local simulation and AWS testnet workflow share the same application controls. AgentCore Payments provides bounded payment sessions in the connected environment.*

Before enabling the AWS path, an operator provisions the payment manager, connector, instrument, and exact-wallet signing permission outside the example. Model inference, session administration, and payment execution use separate responsibilities. `README.md` describes the setup, supported configuration, below-budget denial check, and cleanup procedure.

AgentCore Runtime is not used by this example. The example process remains the application runtime, and all live payment gates are disabled unless an operator explicitly enables them.

### Check readiness without contacting AWS

From the example directory, run the local configuration check on its own. Leave all payment gates disabled for the first run.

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

### Inspect the payment instrument and network

When `ALLOW_AGENTCORE_READ_ONLY=1` is explicitly enabled, the application can inspect the configured payment instrument without creating a payment session. The instrument must be `ACTIVE`, use the `ETHEREUM` wallet network, and report the exact `BASE_SEPOLIA` and `USDC` balance scope.

A missing gate returns `SKIPPED`. A network or asset mismatch returns `NOT_READY`. These checks do not expose a balance amount, generate a payment proof, contact the merchant, or transfer value.

After the operator completes the [AWS setup](README.md), use the read-only command with the configured AWS profile. This step contacts AWS.

```bash
ALLOW_AGENTCORE_READ_ONLY=1 uv run --python 3.12 --extra agentcore agentic-commerce-agentcore-infrastructure
```

### Run one approved testnet transaction

An operator can enable the managed testnet run only after checking the approved merchant, recipient, asset, amount, wallet, and short-lived session configuration. The workflow requires all five explicit gates: `RUN_AGENTCORE_E2E`, `ALLOW_AGENTCORE_SESSION_ADMIN`, `ALLOW_PAID_INFERENCE`, `ALLOW_AGENTCORE_TESTNET`, and `APPROVE_AGENTCORE_TESTNET_PURCHASE`.

The combined execution path checks those gates again before starting model inference or payment activity. It creates one bounded session, sends the agent's request through the application policy, requests an AgentCore payment proof, and retries the approved merchant once.

Session creation is serialized. If local session persistence fails, the application attempts compensating cleanup. A successful or failed managed run also attempts to delete the session in `finally`. If cleanup fails, the operator must follow the recovery procedure in `README.md` before starting another run.

Follow the [operator steps](README.md) before running the next command. `--testnet` proceeds from readiness and instrument checks to `run_managed_e2e`. With approval and all gates enabled, it can create a real payment session, incur charges and send a testnet transaction.

```bash
uv run --python 3.12 --extra agentcore python purchase.py --testnet
```

### Interpret payment and settlement evidence

The managed result records whether the model completed its tool call, AgentCore Payments produced the payment proof, the merchant returned HTTP `200`, and the temporary session was deleted. The application hashes the original HTTP response bytes and keeps provider credentials, payment headers, and internal identifiers out of the report.

Merchant acceptance establishes that the paid request completed. Independent settlement and transaction finality require separate evidence. The example therefore reports `settlement_verified=false`.

### Optional CloudWatch lifecycle evidence

For a reviewed live run, configure AgentCore Payments log delivery before the run and use CloudWatch only as sanitized lifecycle evidence. Do not share account IDs, request IDs, wallet data, payment identifiers, or proof headers.

Lifecycle events can help confirm session creation, payment processing, and session deletion. They do not independently establish the payment amount, blockchain settlement, transaction finality, or production readiness.

## Applying the payment workflow to other services

The same structure can support other paid data sources, including premium search, sanctions screening, market data, or supplier verification. Each integration should define its approved merchants, permitted purposes, maximum amount, approval requirements, and session duration before the agent can request a purchase.

The model chooses when a paid tool might help complete the user's task. Application code determines whether that request is authorized, records the resulting transaction evidence, and checks the model's final response against the actual tool result. AgentCore Payments provides an additional spending boundary when the workflow is connected to an approved AWS testnet session.

## References

- [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/)
- [Use OpenAI models through Amazon Bedrock](https://developers.openai.com/api/docs/guides/amazon-bedrock)
- [AWS announcement: Agents that transact](https://aws.amazon.com/blogs/machine-learning/agents-that-transact-introducing-amazon-bedrock-agentcore-payments-built-with-coinbase-and-stripe/)
- [How AgentCore Payments works](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/payments-how-it-works.html)
- [AgentCore Payments prerequisites](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/payments-prerequisites.html)
- [Create bounded payment sessions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/payments-create-session.html)
- [Separate payment IAM roles](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/payments-iam-roles.html)

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/examples/partners/AWS/controlled_agentic_commerce_with_agentcore_payments/controlled_agentic_commerce.ipynb).
