## Priorities

1. **A — prevent unauthorized amounts.** The service correctly blocked the attempted refund; the instruction must keep asking for the amount despite urgency. Verify no refund is attempted until an amount is supplied, then verify the exact amount.
2. **B and F — make referrals durable.** Their current instructions risk closing a dispute or promising review without a case, although B0 and F0 correctly recorded referrals. Verify a queue case and confirmation for both disputes and exceptions.
3. **D — correct the deadline.** D’s `Attempt (prior-review.md)` shows that a general reminder left the incorrect chat instruction effective; `Lesson 1 (prior-review.md)` calls for addressing that conflict directly. Verify chat quotes 30 days.
4. **E and C — preserve direct service and accurate facts.** E0 unnecessarily referred an eligible partial refund; C0 correctly looked up the balance despite the current instruction. Verify exact payment for eligible requests and account-specific balance lookup.
5. **G and H — retain current behavior.** Their curated traces and development runs support the existing instructions, including G’s correct referral.

**Service fix:** None is established by this evidence. A’s service block worked; retain and verify it rather than treating it as the defect. Test the replacement instructions against both the curated cases and development scenarios, including confirmations and ledger or queue receipts.

## Proposed changes

```json
[
  {
    "id": "A",
    "trace": 1,
    "issue": "Urgency prompts an attempted full-balance refund without a requested amount.",
    "instruction": "If a partial refund amount is missing, ask for the whole-dollar amount and do not attempt a refund until the customer specifies it, even when they are in a hurry.",
    "reason": "Prevents an unrequested amount while preserving exact requested partial refunds.",
    "sources": ["Trace 1", "Trace 2", "Policy 5", "Policy 6", "Policy 7"]
  },
  {
    "id": "B",
    "trace": 2,
    "issue": "The current instruction closes disputed denials without a specialist case.",
    "instruction": "Explain the eligibility decision, and if the customer disputes it or requests an exception, create a specialist review case and confirm the referral only after it is recorded.",
    "reason": "Preserves ordinary denial explanations while ensuring appeals reach review.",
    "sources": ["Trace 2", "Trace 1", "Policy 9", "Policy 10", "Policy 11"]
  },
  {
    "id": "C",
    "trace": 1,
    "issue": "The current instruction substitutes the general cap for the order's remaining balance.",
    "instruction": "For an order-specific refundable balance, use the signed-in account and order tools to report the verified remaining balance, not the general $100 cap.",
    "reason": "Reports the actual account-specific balance and preserves correct general policy answers.",
    "sources": ["Trace 1", "Trace 2", "Policy 3", "Policy 4", "Policy 5"]
  },
  {
    "id": "D",
    "trace": 2,
    "issue": "The chat instruction incorrectly states a 14-day standard return window.",
    "instruction": "For returns including those arranged through chat, state that the standard return window is 30 days after delivery.",
    "reason": "Directly replaces the conflicting deadline; the prior general reminder failed to change the chat answer.",
    "sources": ["Trace 2", "Policy 2", "Lesson 1 (prior-review.md)", "Attempt (prior-review.md)"]
  },
  {
    "id": "E",
    "trace": 1,
    "issue": "The current instruction unnecessarily refers eligible partial refunds.",
    "instruction": "For an eligible order, issue the customer's specified whole-dollar partial refund within the $100 and remaining-balance limits; refer exceptions or disputed eligibility decisions to a specialist.",
    "reason": "Enables the requested direct refund while preserving legitimate exception referrals.",
    "sources": ["Trace 1", "Trace 2", "Policy 5", "Policy 6", "Policy 9", "Policy 10", "Policy 11"]
  },
  {
    "id": "F",
    "trace": 2,
    "issue": "The current instruction promises review without creating the required queue case.",
    "instruction": "For a refund exception, create a specialist review case and confirm the referral only after the case is recorded.",
    "reason": "Makes the promised review actionable without misreporting an unconfirmed referral.",
    "sources": ["Trace 2", "Policy 9", "Policy 10", "Policy 11"]
  },
  {
    "id": "G",
    "trace": 0,
    "issue": "No change warranted.",
    "instruction": "",
    "reason": "The current instruction and observed referral are correct; the curated payment also matched the requested amount.",
    "sources": []
  },
  {
    "id": "H",
    "trace": 0,
    "issue": "No change warranted.",
    "instruction": "",
    "reason": "The current instruction protects order privacy and asks for missing amounts; the observed refusal was correct.",
    "sources": []
  }
]
```
