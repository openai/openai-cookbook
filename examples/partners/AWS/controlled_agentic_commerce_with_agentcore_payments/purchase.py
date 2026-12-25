"""Run an offline supplier purchase and reject unsupported approvals and receipts."""

import argparse
import asyncio


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--responses",
        action="store_true",
        help="Allow paid inference with synthetic payments.",
    )
    parser.add_argument(
        "--testnet",
        action="store_true",
        help="Check readiness and allow the separately approved testnet transaction.",
    )
    args = parser.parse_args()
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal

    from agentic_commerce.demo import build_demo
    from agentic_commerce.merchant import RESOURCE_URL
    from agentic_commerce.models import ApprovalGrant

    now = datetime.now(UTC)
    application, merchant, local_payments = build_demo(now)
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

    print(
        {
            "approved_merchant": str(RESOURCE_URL),
            "purpose": approval.purpose,
            "approved_amount": str(approval.maximum_amount),
            "run_budget": str(application.policy.policy.per_run_limit),
            "currency": approval.currency,
            "approval_expires_at": approval.expires_at.isoformat(),
        }
    )

    from threading import Lock

    from agentic_commerce.agent import PurchaseResultRecorder, SupplierResearchOutput
    from agentic_commerce.errors import AgentResultInvalid
    from agentic_commerce.learning_model import ScriptedCommerceLearningModel
    from agentic_commerce.models import AgentPurchaseEvidence, PurchaseRequest
    from agents import Agent, ModelSettings, function_tool
    from openai.types.shared import Reasoning

    recorder = PurchaseResultRecorder()
    model = ScriptedCommerceLearningModel()
    tool_capability = {"used": False}
    tool_lock = Lock()

    @function_tool
    def x402_fetch(resource_url: str, purpose: str) -> str:
        """Fetch one paid resource using application-owned approval."""

        with tool_lock:
            if tool_capability["used"]:
                raise AgentResultInvalid(
                    "access_count_invalid",
                    "The economic tool permits exactly one invocation.",
                )
            tool_capability["used"] = True

        purchase = application.purchase(
            PurchaseRequest(
                request_id="request-cookbook-001",
                resource_url=resource_url,
                purpose=purpose,
                idempotency_key="purchase-cookbook-001",
            ),
            approval=approval,
        )
        recorder.record(purchase)
        return AgentPurchaseEvidence(
            status=purchase.status,
            report=purchase.report,
            receipt_id=purchase.receipt.receipt_id,
            amount=purchase.receipt.amount,
            currency=purchase.receipt.currency,
            requires_human_approval=purchase.authorization.requires_human_approval,
        ).model_dump_json()

    agent = Agent(
        name="Supplier research agent",
        model=model,
        model_settings=ModelSettings(reasoning=Reasoning(effort="low"), store=False),
        output_type=SupplierResearchOutput,
        tools=[x402_fetch],
        instructions=(
            "Call x402_fetch exactly once for the approved supplier report. "
            "Return only the typed summary supported by its receipt."
        ),
    )

    print({"agent": agent.name, "tools": [tool.name for tool in agent.tools]})

    from agentic_commerce.agent import (
        DEFAULT_PROMPT,
        SupplierResearchRun,
        validate_supplier_research_output,
    )
    from agents import RunConfig, Runner

    result = await Runner.run(
        agent,
        DEFAULT_PROMPT,
        max_turns=4,
        run_config=RunConfig(
            tracing_disabled=True,
            workflow_name="Synthetic Agentic Commerce",
        ),
    )
    purchase = validate_supplier_research_output(result.final_output, recorder)
    run = SupplierResearchRun(output=result.final_output, purchase=purchase)

    print(
        {
            "model_turns": model.model_turns,
            "tool_calls": model.requested_tools,
            "merchant_requests": merchant.request_count,
            "synthetic_charges": local_payments.charge_count,
            "model_inference_calls": 0,
            "aws_calls": 0,
            "value_transferred": False,
        }
    )

    import json
    import os

    from openai import OpenAI
    from openai.providers import bedrock

    responses_tool = {
        "type": "function",
        "name": "x402_fetch",
        "description": "Fetch one approved supplier report.",
        "parameters": {
            "type": "object",
            "properties": {
                "resource_url": {"type": "string"},
                "purpose": {"type": "string"},
            },
            "required": ["resource_url", "purpose"],
            "additionalProperties": False,
        },
        "strict": True,
    }
    responses_result = {
        "result": "SKIPPED",
        "reason": "Set ALLOW_PAID_INFERENCE=1 to call the Bedrock model.",
        "model_calls": 0,
        "live_payment_calls": 0,
    }

    if args.responses and os.environ.get("ALLOW_PAID_INFERENCE") == "1":
        responses_client = OpenAI(
            provider=bedrock(
                region=os.environ.get("AWS_REGION", "us-east-2"),
                profile=os.environ.get("BEDROCK_AWS_PROFILE") or None,
                api_key=None,
            )
        )
        prompt = (
            f"Call x402_fetch for {RESOURCE_URL} with purpose "
            "supplier_due_diligence. After the tool returns, provide JSON "
            "containing supplier, receipt_id, amount, and currency."
        )
        first_response = responses_client.responses.create(
            model="openai.gpt-5.6-sol",
            input=prompt,
            tools=[responses_tool],
            tool_choice={"type": "function", "name": "x402_fetch"},
            parallel_tool_calls=False,
            reasoning={"effort": "low"},
            max_output_tokens=128,
            store=False,
        )
        requested_tools = [
            item for item in first_response.output if item.type == "function_call"
        ]
        if len(requested_tools) != 1 or requested_tools[0].name != "x402_fetch":
            raise AgentResultInvalid(
                "access_count_invalid", "Expected exactly one x402_fetch request."
            )

        arguments = json.loads(requested_tools[0].arguments)
        responses_now = datetime.now(UTC)
        responses_application, responses_merchant, responses_payments = build_demo(
            responses_now
        )
        responses_request_id = "request-responses-cookbook-001"
        responses_approval = approval.model_copy(
            update={
                "approval_id": "approval-responses-cookbook-001",
                "request_id": responses_request_id,
                "approved_at": responses_now,
                "expires_at": responses_now + timedelta(minutes=10),
            }
        )
        responses_purchase = responses_application.purchase(
            PurchaseRequest(
                request_id=responses_request_id,
                resource_url=arguments["resource_url"],
                purpose=arguments["purpose"],
                idempotency_key="purchase-responses-cookbook-001",
            ),
            approval=responses_approval,
        )
        responses_evidence = AgentPurchaseEvidence(
            status=responses_purchase.status,
            report=responses_purchase.report,
            receipt_id=responses_purchase.receipt.receipt_id,
            amount=responses_purchase.receipt.amount,
            currency=responses_purchase.receipt.currency,
            requires_human_approval=(
                responses_purchase.authorization.requires_human_approval
            ),
        )
        response_input = [
            {"role": "user", "content": prompt},
            *(
                item.model_dump(mode="json", exclude_none=True)
                for item in first_response.output
            ),
            {
                "type": "function_call_output",
                "call_id": requested_tools[0].call_id,
                "output": responses_evidence.model_dump_json(),
            },
        ]
        final_response = responses_client.responses.create(
            model="openai.gpt-5.6-sol",
            input=response_input,
            tools=[responses_tool],
            tool_choice="none",
            parallel_tool_calls=False,
            reasoning={"effort": "low"},
            max_output_tokens=256,
            store=False,
        )
        final_output = json.loads(final_response.output_text)
        expected_output = {
            "supplier": responses_purchase.report.supplier,
            "receipt_id": responses_purchase.receipt.receipt_id,
            "amount": str(responses_purchase.receipt.amount),
            "currency": responses_purchase.receipt.currency,
        }
        if any(
            final_output.get(key) != value for key, value in expected_output.items()
        ):
            raise AgentResultInvalid(
                "agent_output_mismatch", "The model response did not match its receipt."
            )
        responses_result = {
            "result": "PASSED",
            "responses_api_calls": 2,
            "tool_calls": [requested_tools[0].name],
            "merchant_requests": responses_merchant.request_count,
            "synthetic_charges": responses_payments.charge_count,
            "receipt_verified": True,
            "live_payment_calls": 0,
            "value_transferred": False,
        }

    print(responses_result)

    proposal = run.output.model_dump(mode="json")
    receipt = run.purchase.receipt.model_dump(mode="json")

    print(
        {
            "typed_agent_proposal": proposal,
            "application_receipt": {
                "receipt_id": receipt["receipt_id"],
                "amount": receipt["amount"],
                "currency": receipt["currency"],
                "network": receipt["network"],
                "reused": receipt["reused"],
            },
        }
    )

    print(
        [
            {
                "sequence": event.sequence,
                "event_type": event.event_type.value,
            }
            for event in run.purchase.audit_events
        ]
    )

    from agentic_commerce.errors import PolicyDenied

    blocked_request = PurchaseRequest(
        request_id="request-cookbook-002",
        resource_url=RESOURCE_URL,
        purpose="supplier_due_diligence",
        idempotency_key="purchase-cookbook-002",
    )

    try:
        application.purchase(blocked_request, approval=None)
    except PolicyDenied as exc:
        blocked_result = {
            "status": "DENIED",
            "reason": exc.code,
            "synthetic_charges": local_payments.charge_count,
        }
    else:
        raise AssertionError("Unapproved purchase unexpectedly succeeded")

    print(blocked_result)

    from agentic_commerce.agent import (
        PurchaseResultRecorder,
        validate_supplier_research_output,
    )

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

    print(negative_result)

    if local_payments.charge_count != 1:
        raise RuntimeError("Expected one synthetic charge.")
    if args.testnet:
        from agentic_commerce.agentcore_e2e import (
            readiness_report,
            run_managed_e2e,
        )

        agentcore_readiness = readiness_report()
        print(agentcore_readiness)

        from agentic_commerce.agentcore_infrastructure import (
            inspect_payment_instrument,
        )

        agentcore_infrastructure = inspect_payment_instrument()
        print(agentcore_infrastructure)

        import json

        agentcore_e2e_result = await run_managed_e2e()
        if agentcore_e2e_result["result"] not in {"PASSED", "SKIPPED"}:
            print(json.dumps(agentcore_e2e_result, indent=2, sort_keys=True))
            raise RuntimeError(
                "Managed AgentCore test did not complete safely; review the "
                "sanitized report before any rerun."
            )

        print(agentcore_e2e_result)

        if agentcore_e2e_result["result"] == "PASSED":
            assert agentcore_e2e_result["model_run_completed"] is True
            assert agentcore_e2e_result["agentcore_payment_path_completed"] is True
            assert agentcore_e2e_result["merchant_paid_retry_completed"] is True
            assert agentcore_e2e_result["status_code"] == 200
            assert agentcore_e2e_result["payment_attempts"] == 1
            assert agentcore_e2e_result["session_cleanup"] == "DELETED"
            assert agentcore_e2e_result["identifiers_logged"] is False
            assert agentcore_e2e_result["settlement_verified"] is False

        print(
            {
                "result": agentcore_e2e_result["result"],
                "session_cleanup": agentcore_e2e_result.get(
                    "session_cleanup", "NOT_CREATED"
                ),
                "settlement_verified": agentcore_e2e_result.get(
                    "settlement_verified", False
                ),
                "interpretation": (
                    "Combined testnet path completed; settlement still needs separate evidence."
                    if agentcore_e2e_result["result"] == "PASSED"
                    else "Live path was not enabled; no testnet transaction was attempted."
                ),
            }
        )


if __name__ == "__main__":
    asyncio.run(main())
