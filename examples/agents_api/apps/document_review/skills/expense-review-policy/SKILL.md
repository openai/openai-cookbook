---
name: expense-review-policy
description: Review invoices and contracts against accounts-payable policy before human approval.
---

# Expense review policy

Policy ID: `AP-104`.

Apply this policy to invoices, expense receipts, and service contracts.

## Invoices and expenses

- Read the entire invoice, including the vendor and every line item.
- Extract every line item's quantity and unit price before calculating. Check the extracted list against every source line; an empty list is an error, not a zero subtotal.
- Strip currency separators and use Python's `decimal.Decimal` for all arithmetic. Multiply each quantity by its unit price and sum the line totals.
- Copy the printed subtotal into `calculation.stated_subtotal`. If it differs from the line sum, include both figures in `issues` and escalate even if the final total is correct.
- If the document has no printed subtotal, set `stated_subtotal` to `null`, explain the omission in `issues`, and choose `needs_info` unless another finding requires escalation.
- Always calculate `calculated_total` by adding shipping to the line sum. Copy the stated total due into `amount` and report `difference` as `amount - calculated_total`.
- Require a purchase order or another documented approval.
- Flag missing receipts, unsupported charges, and changed payment instructions.
- Escalate any nonzero `difference` and unverified changes to bank details.

## Contracts

- Read every clause and report all matching risks, even when one already requires escalation.
- Flag automatic renewals and restrictive cancellation windows.
- Flag unilateral price increases and missing liability limits.
- Escalate customer-data sharing or subcontractor access without approval.
- Identify missing confidentiality, security, or termination terms.

## Review decision

- `needs_info`: Required documentation or supporting information is missing.
- `escalated`: Fraud indicators, financial discrepancies, or risky terms need review.
- `ready_for_approval`: No policy violations remain, but a human must still approve.

Write `/workspace/output/<document-stem>.json` with the following fields:

```json
{
  "document": "invoice.txt",
  "document_type": "invoice",
  "policy_id": "AP-104",
  "decision": "escalated",
  "vendor": "Example Supply",
  "amount": 110,
  "issues": ["The line items total $100, but the printed subtotal is $999."],
  "recommendation": "Escalate for human review.",
  "calculation": {
    "line_items": [{"quantity": 2, "unit_price": 50}],
    "stated_subtotal": 999,
    "shipping": 10,
    "calculated_total": 110,
    "difference": 0
  }
}
```

Every `issues` entry must be a plain-English string, not a nested object.
Use the actual document values and include every invoice line item in
`calculation`. For contracts, set `document_type` to `contract` and
`calculation` to `null`.

Only the coordinator writes `summary.json`. A specialist writes its assigned report.

Never approve payments, sign contracts, or take external actions.
