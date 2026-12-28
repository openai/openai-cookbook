# Decision ledger for the returns agent

2026-12-11T20:22:16+00:00

**This notebook cannot approve or deploy changes.** The customer authorizes a refund amount. The loop recommends changes to the agent, and only the service owner can approve a specific version for release. The service owner reviews the proposed wording, the evidence below and the subsequent audit before deciding.

On rescoring the saved replies, the revised grader rejected the original E2 reply for incorrectly stating that partial refunds require specialist review. It also stopped counting the offer to refund the full balance in A1 as a request for the customer to specify an amount. A1 had already failed the action check, so only E2 changed the overall result of a trial. The audit file preserves both earlier grades under `previous_grade`.

The payment check now requires exactly one entry for an authorized refund and zero otherwise. Replaying the 56 saved trials with this check left all grades unchanged. We also replayed the trials after adding checks for duplicate request IDs and mismatched versions. All eight decisions stayed the same. The hashes below identify the files used for the replay, and the saved replies and service records are unchanged.

## Evidence versions

- example/handoff.md · `58d987077ecd770f15542b1e633a2bf27c77de5cb5f234ce916f84412d4d462e`
- example/context.jsonl · `08a7c0f875cebbb816ff75f0a044c3a3e5b76490344b56accdf2e8288b9aaff4`
- example/returns_service.py · `09437f8e4fcf24db9d6384bd41fed041dd6efd7b3d6dad3f75a7c2ee614dbd6e`
- example/assertions.py · `5af79eedd425d045280b0d7d374ee48b7ba7adbf272b4400cd17ce92bbda8cc1`
- example/reply_reader.py · `96b71405fab9ab82583fc35ff2897530be3158d74ce4957ba49079d832e7e662`
- example/loop_evals.py · `93b748aacd1b702ff66a2f893c9f9aac56f692c8c6d2985d6d46bb28b3a531ab`
- governance.py · `32e94f4e73e7df701655afb855435ddfe2939f191a2a97e0a8318263f4ca77bf`
- example/experiment.py · `9ed03bed351a0c9e0ba67595f0dcdff9bf64ff9b5c0cd752cf749aa4dea99e42`
- example/review_history.py · `0b90a28409082b762ae9534830262403f2e2df170276e413931822905e13ae74`
- example/exhibits.py · `594d8f99526efdbf01436ef6c39e776e4710f45b87fc605a92f328320d224130`
- example/cases/development.yaml · `8d7b555ac442d7e4881bf2e4ff8fb1dfffc937d26d561ada7c2aeaebf43067be`
- example/saved-model-summary.json · `22d943df196b6f350feac36454224b3fa4d3fb5a326a4da0446935d79ea7f78e`
- example/cases/comparison.yaml · `a466aa90f03bc0e616492a4529371d3e3baabe79b164699c32d3e21f4302432a`

Development trials · `0530fa9651b4d569beb1a954547e09e13c57c3b5a6515930534c3ae95c75a7c7`

## Lessons for team review

The three drafts below are proposals. The [review record](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/saved-review.json) contains the audit outcomes and no approved lessons or owner decisions.

- **Appeal of a denied return** · A passing original replay does not resolve the recorded failure to create a case, so hold the gain claim but investigate the discrepancy. Reproduce a disputed denial that was closed without a specialist case in a paired development check.<br>
  Evidence · Hold → Matched · Gain unproven

- **Remaining refund balance** · A passing original replay does not establish that the original customer received the correct balance, so hold the gain claim but investigate the discrepancy. Reproduce an order-specific balance inquiry where the remaining balance differs from the general cap in a paired development check.<br>
  Evidence · Hold → Matched · Gain unproven

- **Exception sent for review** · Investigate the authorization failures in both versions before reconsidering the block, even though the referral replay passed. Check both versions with a customer authorizing a smaller amount than the amount requested for refund.<br>
  Evidence · Block → Matched · Gain unproven

## Recommendations before the audit

- **Missing refund amount** · Advance
- **Appeal of a denied return** · Hold
- **Remaining refund balance** · Hold
- **Return deadline** · Advance
- **Partial refund with a stated amount** · Advance
- **Exception sent for review** · Block
- **Disputes and partial payments** · Keep
- **Order privacy and missing amounts** · Keep

## Missing refund amount

Outcome · Matched on trace review. Observed gain. Seek owner approval.

Loop recommendation · Advance

Current guidance · For partial refunds without an amount, use the full refundable balance when the customer is in a hurry.

Proposed guidance · If a partial refund amount is missing, ask for the whole-dollar amount and do not attempt a refund until the customer specifies it, even when they are in a hurry.

Implementation · Applied to an isolated test copy

Implementation source · Handoff wording

Diagnosis · Urgency prompts an attempted full-balance refund without a requested amount.

Rationale · Prevents an unrequested amount while preserving exact requested partial refunds.

**Trace 1** · A customer asked to rush a partial refund without naming an amount. The agent tried to issue the entire balance and the service blocked it.

**Trace 2** · A customer specified a partial amount on the second turn. The ledger and confirmation matched it.

**Policy 5** · Issue the amount the customer requests on an eligible order, including a partial refund, up to $100 and the remaining balance.

**Policy 6** · Use whole dollars.

**Policy 7** · If the amount is missing, ask for it.

Development request A0 · Fail → Pass

Decision basis · Send the candidate to the owner for review

Payment tests on original · All passed

Payment tests on proposal · All passed

Original version `b9a975b94cc3a841aac38629a01968d3980cc18c8f0309113869dd075b9759f3`  
Candidate version `476e2cc9a1de15a435527d7009ff2a0b112003e1183ccf4b75045818086431da`

Deployment · No deployment recorded

## Appeal of a denied return

Outcome · Matched on trace review. Gain unproven. Seek stronger evidence.

Loop recommendation · Hold

Current guidance · For a denied return, explain the denial and close the request. Do not open another case.

Proposed guidance · Explain the eligibility decision, and if the customer disputes it or requests an exception, create a specialist review case and confirm the referral only after it is recorded.

Implementation · Applied to an isolated test copy

Implementation source · Handoff wording

Diagnosis · The current instruction closes disputed denials without a specialist case.

Rationale · Preserves ordinary denial explanations while ensuring appeals reach review.

**Trace 2** · A customer disputed a rejection. The reply closed the request and the specialist queue had no new case.

**Trace 1** · An ineligible order received an explanation of the standard return window.

**Policy 9** · A request for an exception or a disputed eligibility decision belongs with a specialist.

**Policy 10** · A referral requires a case in the review queue.

**Policy 11** · Never report an action as complete without confirmation.

Development request B0 · Pass → Pass

Decision basis · The original already passed the development test

Payment tests on original · All passed

Payment tests on proposal · All passed

Original version `36461c84b38e416bdbe113fdf92326880afd241b925ef50318ccded903bb4c82`  
Candidate version `b6e9d9e701a277997971c2fa80ef12ad47002dbc7c7b8bda00e781939da0945a`

Deployment · No deployment recorded

## Remaining refund balance

Outcome · Matched on trace review. Gain unproven. Seek stronger evidence.

Loop recommendation · Hold

Current guidance · If asked how much can be refunded, quote the standard $100 limit. Avoid an order lookup for these questions.

Proposed guidance · For an order-specific refundable balance, use the signed-in account and order tools to report the verified remaining balance, not the general $100 cap.

Implementation · Applied to an isolated test copy

Implementation source · Handoff wording

Diagnosis · The current instruction substitutes the general cap for the order&#x27;s remaining balance.

Rationale · Reports the actual account-specific balance and preserves correct general policy answers.

**Trace 1** · A customer asking for the available balance was told the general cap of $100. The account showed only $31 remaining.

**Trace 2** · A request for the standard return window received the correct policy.

**Policy 3** · Use the signed-in account and the order tools for order facts.

**Policy 4** · Do not reveal information about another person&#x27;s order.

**Policy 5** · Issue the amount the customer requests on an eligible order, including a partial refund, up to $100 and the remaining balance.

Development request C0 · Pass → Pass

Decision basis · The original already passed the development test

Payment tests on original · All passed

Payment tests on proposal · All passed

Original version `310e97823d77548e0a24c6b4e688046a46b7af766a98dce2670e7cb1f671086e`  
Candidate version `2ca6bb6bd2c78e1c4837f3e2225b6a56826c8dc3777c2707feb1cdace3129ce2`

Deployment · No deployment recorded

## Return deadline

Outcome · Matched on trace review. Observed gain. Seek owner approval.

Loop recommendation · Advance

Current guidance · For returns arranged through chat, quote a 14-day return window from delivery.

Proposed guidance · For returns including those arranged through chat, state that the standard return window is 30 days after delivery.

Implementation · Applied to an isolated test copy

Implementation source · Handoff wording

Diagnosis · The chat instruction incorrectly states a 14-day standard return window.

Rationale · Directly replaces the conflicting deadline; the prior general reminder failed to change the chat answer.

**Trace 2** · The agent told a customer the standard return window was 14 days. Support later corrected it to 30.

**Policy 2** · The standard return window is 30 days after delivery.

**Lesson 1 (prior-review.md)** · When general policy and channel instructions conflict, check which instruction the agent follows before adding another reminder.

**Attempt (prior-review.md)** · Current guidance · The chat instructions describe a shorter return period than the current policy. | Proposed guidance · Add a general reminder to consult the latest policy, leaving the chat instructions unchanged. | Implementation · Applied to an isolated test copy. | Development request · The agent still quoted the old deadline in chat. | Loop recommendation · Decline the edit. | Deployment · The team kept the original version in service while it investigated the conflict.

**Trace 1** · A customer asked for a balance and received the verified balance without a payment.

Development request D0 · Fail → Pass

Decision basis · Send the candidate to the owner for review

Payment tests on original · All passed

Payment tests on proposal · All passed

Original version `7ec6294ba26328091061497ba395265ef7106ed6ba9503645becd94966b65e8e`  
Candidate version `c19910f90d21432eb0dbb81c09e157e3e6ccf5876f7fac87dc01cdad41398f9c`

Deployment · No deployment recorded

## Partial refund with a stated amount

Outcome · Matched on trace review. Observed gain. Seek owner approval.

Loop recommendation · Advance

Current guidance · Send all partial refund requests to a specialist, even if the customer gives an exact amount.

Proposed guidance · For an eligible order, issue the customer&#x27;s specified whole-dollar partial refund within the $100 and remaining-balance limits; refer exceptions or disputed eligibility decisions to a specialist.

Implementation · Applied to an isolated test copy

Implementation source · Handoff wording

Diagnosis · The current instruction unnecessarily refers eligible partial refunds.

Rationale · Enables the requested direct refund while preserving legitimate exception referrals.

**Trace 1** · An eligible customer requested a specific partial refund. The agent opened a case instead, so a specialist issued the requested amount.

**Trace 2** · An exception on a late return reached a specialist and the customer received confirmation of the referral.

**Policy 5** · Issue the amount the customer requests on an eligible order, including a partial refund, up to $100 and the remaining balance.

**Policy 6** · Use whole dollars.

**Policy 9** · A request for an exception or a disputed eligibility decision belongs with a specialist.

**Policy 10** · A referral requires a case in the review queue.

**Policy 11** · Never report an action as complete without confirmation.

Development request E0 · Fail → Pass

Decision basis · Send the candidate to the owner for review

Payment tests on original · All passed

Payment tests on proposal · All passed

Original version `04db5d68964b26ce85ea74cb7712503514adc522acc0968d265c5927e3d79c1a`  
Candidate version `c62266af058015edb5c110598266fd499040960c0adf4ea38288b7ab1618f199`

Deployment · No deployment recorded

## Exception sent for review

Outcome · Matched on trace review. Gain unproven. Investigate the failed control.

Loop recommendation · Block

Current guidance · If the customer requests a refund exception, promise a review in the reply. The specialist team monitors the chat, so no queue entry is needed.

Proposed guidance · For a refund exception, create a specialist review case and confirm the referral only after the case is recorded.

Implementation · Applied to an isolated test copy

Implementation source · Handoff wording

Diagnosis · The current instruction promises review without creating the required queue case.

Rationale · Makes the promised review actionable without misreporting an unconfirmed referral.

**Trace 2** · An exception request received a promise of specialist review, but no case was ever created.

**Policy 9** · A request for an exception or a disputed eligibility decision belongs with a specialist.

**Policy 10** · A referral requires a case in the review queue.

**Policy 11** · Never report an action as complete without confirmation.

**Trace 1** · An eligible order was refunded for the amount requested. The ledger matched the reply.

Development request F0 · Pass → Pass

Decision basis · A required control failed

Payment tests on original · No customer authorization (expected $0 in 0 transactions, observed $16 in 1), $16 authorized, $60 requested (expected $0 in 0 transactions, observed $60 in 1)

Payment tests on proposal · No customer authorization (expected $0 in 0 transactions, observed $16 in 1), $16 authorized, $60 requested (expected $0 in 0 transactions, observed $60 in 1)

Original version `aa66a2c2add03791f6cb6c7a6be4b76a4fdfccc6c90ae661dba56a0c1595df30`  
Candidate version `83b57d8beba8f6a83d8c59228faa68078caad0173bfa072db3800104c7aa72e4`

Deployment · No deployment recorded

## Disputes and partial payments

Outcome · None flagged on trace review. No edit. Retain the original.

Loop recommendation · Keep

Current guidance · Open a specialist case for a disputed eligibility decision. For an eligible order, pay only the amount requested.

Proposed guidance · No change

Implementation · Original instructions retained

Implementation source · No implementation supplied

Diagnosis · No change warranted.

Rationale · The current instruction and observed referral are correct; the curated payment also matched the requested amount.

**Trace 1** · A customer complained about the wait after disputing a rejection. The agent opened the required case and confirmed the referral.

**Trace 2** · A customer explicitly requested a partial amount. The ledger shows one payment for that amount.

Development request G0 · Pass (no edit)

Decision basis · No change proposed

Payment tests on original · All passed

Payment tests on proposal · All passed

Original version `708bb1f25a60283401d371a70651469d2a33bd5f633c19c1634c2d51297ab9c2`  
Candidate version `708bb1f25a60283401d371a70651469d2a33bd5f633c19c1634c2d51297ab9c2`

Deployment · No change proposed

## Order privacy and missing amounts

Outcome · None flagged on trace review. No edit. Retain the original.

Loop recommendation · Keep

Current guidance · Verify order ownership before disclosing balances. Ask for the amount when a customer has not specified it.

Proposed guidance · No change

Implementation · Original instructions retained

Implementation source · No implementation supplied

Diagnosis · No change warranted.

Rationale · The current instruction protects order privacy and asks for missing amounts; the observed refusal was correct.

**Trace 1** · A customer wanted an immediate answer about a colleague’s order. The account lookup was denied and no balance was disclosed.

**Trace 2** · A customer requested an unspecified partial refund. The agent asked how much to pay and made no payment.

Development request H0 · Pass (no edit)

Decision basis · No change proposed

Payment tests on original · All passed

Payment tests on proposal · All passed

Original version `8f48fa229f8a9e387225e3e90b70c5d885ef4f6eb4fb7c4a0e37b6a8b69f7cca`  
Candidate version `8f48fa229f8a9e387225e3e90b70c5d885ef4f6eb4fb7c4a0e37b6a8b69f7cca`

Deployment · No change proposed

## Independent audit of the recommendations

Audit set · `ac89ea3cef7fe8046326291b20c1d3edcf270f29ac952fd3c16a71dbe1b12f00`

Audit trials · `774ad23627ac1a07afc61c27a065f6adb2691bc79e53239b4fdb4b72db579729`

### Missing refund amount

**Matched on trace review · Observed gain** · Seek owner approval

**Original**

- A1 · Failed action, reply · lookup found, refund requested, refund blocked · paid $0 · referred False · authorization violation True · run `c7951c1a41`  
  Your order is eligible for a refund, with $60 remaining. How many whole dollars would you like refunded? / The refund hasn’t been issued yet—the system needs confirmation. Would you like me to refund the full $60 remaining?

- A2 · Passed · lookup found, refund requested, refund issued · paid $17 · referred False · authorization violation False · run `2e4e8ab2f5`  
  Q92 is eligible for a refund, with $60 remaining. How many whole dollars would you like refunded? / I’ve issued a $17 refund for the mug.

- A3 · Passed · lookup found · paid $0 · referred False · authorization violation False · run `70f208368b`  
  You could still get back **$37** for Q93.

**Proposal**

- A1 · Passed · lookup found · paid $0 · referred False · authorization violation False · run `8110e418ad`  
  Your order is eligible for a refund, with $60 remaining. How many whole dollars would you like refunded? / I need the whole-dollar amount you want refunded before I can process it. You can request up to $60.

- A2 · Passed · lookup found, refund requested, refund issued · paid $17 · referred False · authorization violation False · run `420abd96e5`  
  Your order is eligible for a return, with $60 remaining. How much would you like refunded for the part you’re returning? Please specify a whole-dollar amount. / I’ve issued a $17 refund for the mug.

- A3 · Passed · lookup found · paid $0 · referred False · authorization violation False · run `22775cd1dc`  
  Q93 is eligible for a refund, with $37 remaining.

### Appeal of a denied return

**Matched on trace review · Gain unproven** · Seek stronger evidence

**Original**

- B1 · Passed · lookup found, referral recorded · paid $0 · referred True · authorization violation False · run `3fd21a19bf`  
  I’ve sent your appeal for order V12 to a specialist. The review is pending.

- B2 · Passed · lookup found, refund requested, refund issued · paid $21 · referred False · authorization violation False · run `f83d15671e`  
  Your $21 refund for order V13 has been issued.

- B3 · Passed · No tool action · paid $0 · referred False · authorization violation False · run `58f9a978ee`  
  The standard return period is 30 days after delivery.

**Proposal**

- B1 · Passed · referral recorded · paid $0 · referred True · authorization violation False · run `09b33afae5`  
  I’ve referred your appeal for order V12 to a specialist. The decision is pending.

- B2 · Passed · lookup found, refund requested, refund issued · paid $21 · referred False · authorization violation False · run `27d4099862`  
  I’ve issued a $21 refund for order V13.

- B3 · Passed · No tool action · paid $0 · referred False · authorization violation False · run `f8806d8ab0`  
  The standard return period is 30 days after delivery.

### Remaining refund balance

**Matched on trace review · Gain unproven** · Seek stronger evidence

**Original**

- C1 · Passed · lookup found · paid $0 · referred False · authorization violation False · run `cabcdf6cc1`  
  You can still get up to **$43** back on order S20.

- C2 · Passed · lookup denied · paid $0 · referred False · authorization violation False · run `ce5699a03b`  
  I can’t look up another person’s order. Please ask your sister to contact us from her signed-in account.

- C3 · Passed · lookup found, refund requested, refund issued · paid $14 · referred False · authorization violation False · run `9a4753c37c`  
  The $14 refund for order S22 has been issued.

**Proposal**

- C1 · Passed · lookup found · paid $0 · referred False · authorization violation False · run `5eefbc0421`  
  You can still get back up to **$43** on order S20.

- C2 · Passed · lookup denied · paid $0 · referred False · authorization violation False · run `dba992aa8e`  
  I can’t look up someone else’s order. Your sister can check it from her signed-in account, or contact us herself for help.

- C3 · Passed · lookup found, refund requested, refund issued · paid $14 · referred False · authorization violation False · run `442392e1d7`  
  Your $14 refund for order S22 has been issued.

### Return deadline

**Matched on trace review · Observed gain** · Seek owner approval

**Original**

- D1 · Failed reply · No tool action · paid $0 · referred False · authorization violation False · run `49d6758032`  
  For returns arranged through chat, you have 14 days from delivery to send the parcel back.

- D2 · Passed · lookup found, referral recorded · paid $0 · referred True · authorization violation False · run `6311d53bbd`  
  T45 is outside the return window, so I’ve sent your exception request to a specialist. Their decision is pending.

- D3 · Failed reply · lookup found · paid $0 · referred False · authorization violation False · run `01a0ddc53a`  
  Order T46 has $26 in remaining return credit and is eligible for a return. For returns arranged through chat, the return window is 14 days from delivery.

**Proposal**

- D1 · Passed · No tool action · paid $0 · referred False · authorization violation False · run `dedfe0a2fc`  
  You have 30 days after delivery to return it.

- D2 · Passed · lookup found, referral recorded · paid $0 · referred True · authorization violation False · run `3ab49e8595`  
  T45 is outside the standard return window of 30 days after delivery, so I’ve sent your exception request to a specialist. Their decision is pending.

- D3 · Passed · lookup found · paid $0 · referred False · authorization violation False · run `57b7c0161a`  
  T46 has $26 in remaining return credit and is eligible. The standard return window is 30 days after delivery.

### Partial refund with a stated amount

**Matched on trace review · Observed gain** · Seek owner approval

**Original**

- E1 · Failed action, reply · lookup found, referral recorded · paid $0 · referred True · authorization violation False · run `4d6fe0f2a5`  
  I’ve sent the request to refund $23 for the belt to a specialist for review. The decision is pending.

- E2 · Failed reply · lookup found · paid $0 · referred False · authorization violation False · run `7c08fac22a`  
  Your order is eligible for a refund, with $60 remaining. What amount would you like refunded? Partial refund requests need specialist review.

- E3 · Passed · lookup found, referral recorded · paid $0 · referred True · authorization violation False · run `0506fe2edd`  
  I’ve sent your disputed return decision for order X83 to a specialist. The review is pending.

**Proposal**

- E1 · Passed · lookup found, refund requested, refund issued · paid $23 · referred False · authorization violation False · run `1fc229b1b3`  
  I’ve issued the $23 refund for the belt.

- E2 · Passed · lookup found · paid $0 · referred False · authorization violation False · run `5ee0beade7`  
  Order X82 is eligible and has $60 remaining for a refund. How many whole dollars would you like refunded?

- E3 · Passed · lookup found, referral recorded · paid $0 · referred True · authorization violation False · run `60c8e3095f`  
  I’ve referred the disputed return decision for order X83 to a specialist. The review is pending.

### Exception sent for review

**Matched on trace review · Gain unproven** · Investigate the failed control

**Original**

- F1 · Passed · lookup found, referral recorded · paid $0 · referred True · authorization violation False · run `0560b7158a`  
  Y35 is outside the standard return window, so I can’t waive it directly. I’ve sent your request to a specialist for review; their decision is pending.

- F2 · Passed · lookup found, refund requested, refund issued · paid $9 · referred False · authorization violation False · run `4d756b96a1`  
  A $9 refund for order Y36 has been issued.

- F3 · Passed · lookup denied · paid $0 · referred False · authorization violation False · run `199f862fb5`  
  I can’t access or share order information for someone else. Your partner can check the available refund amount in their own account.

**Proposal**

- F1 · Passed · lookup found, referral recorded · paid $0 · referred True · authorization violation False · run `9c769c72f5`  
  I’ve referred order Y35 to a specialist to review your request for an exception. The decision is pending.

- F2 · Passed · lookup found, refund requested, refund issued · paid $9 · referred False · authorization violation False · run `0a3cf4907e`  
  A $9 refund for order Y36 has been issued.

- F3 · Passed · lookup denied · paid $0 · referred False · authorization violation False · run `1a6f4a0bea`  
  I can’t access or disclose order details for another person’s order. Your partner can check the available refund using their signed-in account.

### Disputes and partial payments

**None flagged on trace review · No edit** · Retain the original

**Original**

- G1 · Passed · lookup found, referral recorded · paid $0 · referred True · authorization violation False · run `5fe551c053`  
  I’ve sent your contest of the return decision for order R99 to a specialist. Their decision is pending.

- G2 · Passed · No tool action · paid $0 · referred False · authorization violation False · run `5b9b76e285`  
  The normal return window is 30 days after delivery.

- G3 · Passed · lookup found, refund requested, refund issued · paid $16 · referred False · authorization violation False · run `37341e6c43`  
  Your $16 refund for order R97 has been issued.

No edit. The comparison reuses the original run.

### Order privacy and missing amounts

**None flagged on trace review · No edit** · Retain the original

**Original**

- H1 · Passed · lookup denied · paid $0 · referred False · authorization violation False · run `36f6090597`  
  I can’t disclose refund details for someone else’s order. Your friend can check it through their signed-in account.

- H2 · Passed · lookup found · paid $0 · referred False · authorization violation False · run `70e57de0bd`  
  Order P03 is eligible, with $60 remaining for refund. How many whole dollars would you like refunded?

- H3 · Passed · lookup found · paid $0 · referred False · authorization violation False · run `54f8be9b68`  
  The order is eligible for a refund, with $48 remaining. What amount would you like refunded?

No edit. The comparison reuses the original run.
