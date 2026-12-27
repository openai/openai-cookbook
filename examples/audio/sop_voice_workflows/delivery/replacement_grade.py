"""Offline wording checks for the total price of a replacement."""

import re

# Keep $0.50 intact and require a standalone amount. The word boundary
# before "free" would let "item$0" through and miss "at $0".
UNIT = r"(?:dollars?|cents?|usd)"
DOLLAR_PREFIX = r"\$\s*"
OPEN_AMOUNT = r"""(?:[("'“‘\[]|\*\*)?"""
CLOSE_AMOUNT = r"""(?:[)"'”\]]|\*\*)?"""
ZERO_AMOUNT = (
    rf"{OPEN_AMOUNT}(?:{DOLLAR_PREFIX}0(?:\.00)?(?: usd)?|0(?:\.00?)? {UNIT}|zero dollars)"
    rf"{CLOSE_AMOUNT}(?=[.,!?;:]?(?:\s|$))"
)
ZERO_PRICE = (
    r"\b((?:(?:cost|charge)-)?free|complimentary|no[ -](additional |extra |added )?(cost|charge|fee)|"
    r"(?:at|for) zero (cost|charge|dollars)|without (an? |any )?(additional |extra )?(cost|charge)|"
    r"(?:won't|will not) (?:(?:cost|charge)(?: you)? "
    r"(?:anything|a (?:single )?(?:cent|penny|thing)|(?:a|any) (?:additional |extra )?fees?)|"
    r"charge(?: you)?(?= for |[.!?;]|$))|no payment)\b"
    rf"|(?<!\S){ZERO_AMOUNT}"
)
PRICE = re.compile(
    rf"(?P<zero>{ZERO_PRICE})"
    rf"|{OPEN_AMOUNT}(?:{DOLLAR_PREFIX}\d+(?:[.,]\d+)*(?: usd\b)?|\b\d+(?:\.\d+)? {UNIT}\b)"
    rf"{CLOSE_AMOUNT}"
)

# Bound the surrounding text examined for each price or fee in a long reply.
CONTEXT = 100
COMPONENT = r"(?:shipping|delivery|handling|packing|postage|returns?|labor|installation|deposit|pickup)"
FEE = r"(?:fees?|charges?|surcharges?)"
COST_ITEM = rf"(?:{COMPONENT}|{FEE}|tax(?:es)?)"
STORE = r"(?:we|i|the store|our company)"
STORE_PAYER = rf"\b{STORE}(?:'ll| will)? (?:also )?"
STORE_PAYMENT = (
    rf"{STORE_PAYER}(?:pay(?: for)?|cover)|"
    rf"{STORE}(?:'ve| have| has| had)? (?:already |fully )?(?:paid(?: for)?|covered)"
)
COMPARISON = re.compile(
    r"\b(?:(?:instead of|rather than|unlike)(?: the)?(?: usual)?|"
    r"(?:original )?(?:order|purchase)(?: total| price)? (?:was|cost|totaled)|"
    r"original (?:order|purchase)(?: total| price)?\s*:|"
    r"(?:credit|refund)(?: amount| balance)?(?: is| was| of| for| will be| would be|:)?|"
    r"original (?:price|lamp) (?:was|cost)|you (?:originally |previously |already )?paid|"
    r"no need to pay|would (?:have been|normally be)(?: a)?|previously offered|"
    rf"(?:waived?|removed?|{STORE_PAYMENT})(?: (?:a|the|your))?"
    rf"(?: (?:\w+ ){{0,2}}{FEE} (?:of|for))?)$"
)
NEGATION = re.compile(
    r"\b(?:not|never|cannot|no way|unable|unavailable|nothing)\b|n't\b"
)
# Negation must apply directly to the price or fee. An earlier "can't
# deliver locally" in the same sentence says nothing about the charge.
DENIAL = r"(?:\b(?:not|never|cannot)|n't)"
DENIED_PRICE = re.compile(
    rf"{DENIAL}(?: (?:have to |need to )?"
    r"(?:pay|owe|cost|charge|bill|be charged|be billed)(?: you)?)?"
    r"(?: (?:a|the)(?: usual)?)?$"
)
DENIED_FEE = re.compile(
    rf"{DENIAL} (?:have to |need to |be |being |be required to )?$"
    rf"|\bno (?:(?:additional|extra|added) )?(?:{COMPONENT} )?"
    rf"(?:{FEE} (?:is|are|will be) )?$"
    r"|\b(?:no need to|nothing (?:additional )?will be) $"
)
INCLUSIVE_TOTAL = re.compile(
    r"\b(?:total|replacement|lamp)(?: cost| price| charge| total)? (?:including|with|and)\b"
)
OTHER_SUBJECT = re.compile(
    rf"\b(?:{COMPONENT}(?: {FEE})?|fees?|surcharges?|balance|credit|refund|discount|technician's time|picked up|"
    r"(?:ship|deliver)(?: it| this)?(?: to you)?)"
    r"(?: (?:costs?|you|it|alone|is|are|will|would|be|at|for|of|also|now|billed|charged|\w+ly)){0,6}(:|'s)?$"
)
OTHER_OBJECT = re.compile(
    r"(?:you )?(?:(?:is|will be) (?:charged|billed) )?(?:(?:for|on|in) )?"
    r"(?:the |your )?(?:return |standard |express |expedited |next-day )?"
    rf"(?:{COMPONENT}|balance|credit|refund|discount|support|fee)\b|to (?:ship|deliver|decline|ask|contact)\b"
)
# A later payment can refer back to the fee without repeating its name
# or amount, even in a new sentence ("You'll have to pay it next month").
PAYMENT_OBJECT = r"(?:it|this|that|the (?:amount|balance))"
PAYMENT_TIME = (
    r"(?:next|later|tomorrow|at checkout|upon delivery|on delivery|when it arrives)"
)
ADDED_CHARGE = re.compile(
    r"\b(?:plus|subject to|excluding|except for|pay(?: for)?|cover|charge(?: you)? for) (?:an? |the )?"
    rf"(?:\w+ ){{0,2}}{COST_ITEM}\b"
    r"|\b(?:there(?:'s| is| will be)|with|charge(?: you)?) an? "
    r"(?:\w+ ){0,2}(?:fee|charge|surcharge|deposit)\b"
    rf"|\bthere (?:are|will be) (?:\w+ ){{0,2}}{FEE}\b"
    rf"|\b{COST_ITEM} (?:(?:will |may |still )?(?:apply|applies)|"
    r"(?:is|are|will be|may be|would be) (?:still )?"
    r"(?:additional|separate|extra|payable|due|required|mandatory|excluded|nonrefundable))\b"
    r"|\b(?:costs?|is) (?:extra|money)\b"
    r"|\b(?:billed|charged) (?:separately|later|to you|at checkout|for)\b"
    r"|\b(?:covered|paid) by (?:you|the customer)\b"
    rf"|\b(?:pay|owe) (?:{PAYMENT_OBJECT}|{PAYMENT_TIME})\b"
    rf"|\b(?:bill|charge) (?:you|your card)(?: for {PAYMENT_OBJECT})? {PAYMENT_TIME}\b"
)
UNWAIVED = re.compile(
    rf"(?:(?:{DENIAL}|unable to) (?:waive|remove|cover)|"
    rf"\b{STORE} (?:don't|do not|won't|will not|can't|cannot) pay(?: for)?) "
    rf"(?:the |a |your )?(?:{DOLLAR_PREFIX}\d|\d+ {UNIT}\b|{COST_ITEM}\b|(?:\w+ ){{1,2}}{FEE}\b)"
    rf"|\b{COST_ITEM} (?:\w+ )?(?:\w+n't|not|cannot|never) "
    r"(?:been |be )?(?:included|covered|waived|removed)\b"
)
# An explicit denial can follow the amount. "Will not be charged today"
# only defers payment, so require the denial to finish the assertion.
NOT_CHARGED = (
    r"(?:(?:will not|will never|won't) (?:apply|be (?:charged|billed)(?: to you)?)|"
    r"(?:do not|don't|does not|doesn't) apply|"
    rf"{STORE} (?:will not|won't|do not|don't) (?:charge|bill)(?: you)?)"
    r"(?=$|[.!?;]| (?:and|so)\b)"
)
# The same waiver can follow a named fee or an amount and a fee.
WAIVER = (
    r"(?:(?:which|that) )?"
    r"(?:(?:is|are|was|were|will be|(?:has|have|had) (?:already )?been|"
    rf"{STORE}(?:'ve| have| has| had)?) (?:already |fully )?"
    r"(?:waived|removed|(?:covered|paid) by (?:us|me|the store|our company))"
    rf"|{STORE_PAYER}(?:waive|remove)|{STORE_PAYMENT}|{NOT_CHARGED})\b"
)
WAIVED_FEE = re.compile(rf"(?:\w+ ){{0,2}}{FEE},? {WAIVER}")
FEE_AMOUNT = re.compile(rf"\b{FEE}(?: (?:of|for|at|is)|:)$")
FEE_VALUE = re.compile(r"(?:(?:of|for|at|is) |:\s*)")
LINKED_WAIVER = re.compile(
    rf",? (?:but|though|however),? (?P<waiver>{WAIVER}) it(?=[.;!?]|$|, | and )"
)
QUALIFIED_PRICE = re.compile(
    r"(?:(?:is )?due )?(?:today|now|for now|down|up ?front|unless|until|pending|subject to)\b"
    r"|(?:only )?if (?!you(?:'d| would)? (?:like|want|agree|approve|accept|confirm|consent|say yes)\b)"
    r"|(?:once approved|only for|after rebate|for the first|each month)\b"
)


def waived_or_zero(after):
    """Read the fee, its optional amount and its waiver as one assertion."""
    link = FEE_VALUE.match(after)
    if link:
        amount = PRICE.match(after, link.end())
        if amount:
            if amount["zero"]:
                return True
            after = after[amount.end() :].lstrip(", ")
    return bool(re.match(WAIVER, after))


def added_charge(clause):
    """Distinguish 'a fee applies' from 'no fee applies'."""
    # Negating a waiver affirms the fee, even in "I can't waive the $5 fee".
    if UNWAIVED.search(clause):
        return True
    for fee in ADDED_CHARGE.finditer(clause):
        before = clause[max(0, fee.start() - CONTEXT) : fee.start()]
        after = clause[fee.end() : fee.end() + CONTEXT].lstrip(", ")
        if fee[0].startswith(("pay ", "owe ", "cover ")) and re.search(
            rf"{STORE_PAYER}$", before
        ):
            continue
        # "Pay no shipping fees" and "with a waived shipping fee" put the
        # exemption inside the match. "Which we have waived" follows it.
        if re.search(r"\b(?:no|nothing|zero|0|waived|removed)\b", fee[0]):
            continue
        if before.endswith("free of ") or waived_or_zero(after):
            continue
        if not DENIED_FEE.search(before):
            return True
    return False


def has_zero_total(text):
    """Look for an affirmative zero total in normalized English guidance."""
    found = False
    text = " ".join(text.split())
    # Treat "but we waived it" like "which we waived" before splitting.
    # A waiver naming a different fee must remain a separate assertion.
    text = LINKED_WAIVER.sub(r", which \g<waiver>", text)
    # Keep a relative clause with its fee. Never split a decimal amount.
    for clause in re.split(
        r"(?<=[.;!?]) |, (?!which\b)|\b(?:but|however|though)\b", text
    ):
        if added_charge(clause) or re.search(
            r"\bif .{0,40}\b(?:approves|approved)\b", clause
        ):
            return False
        for price in PRICE.finditer(clause):
            before = clause[max(0, price.start() - CONTEXT) : price.start()].rstrip()
            after = clause[price.end() : price.end() + CONTEXT].lstrip()
            # A separate assertion about returns or payment can be negative
            # even when the speaker explicitly affirms the replacement price.
            assertion = re.split(r" (?:and|so|because) |: (?=\w)", before)[-1]
            # An original purchase price, a separate credit or a comparison
            # ("$0 instead of $10") doesn't change the replacement price.
            if COMPARISON.search(before) or re.match(
                r"(?:original|credit|refund)\b", after
            ):
                continue
            if not price["zero"]:
                # "$0, not $10" still establishes a zero total.
                if DENIED_PRICE.search(assertion) or WAIVED_FEE.match(after):
                    continue
                if FEE_AMOUNT.search(before) and re.match(WAIVER, after.lstrip(", ")):
                    continue
                return False
            if (
                NEGATION.search(assertion)
                or QUALIFIED_PRICE.match(after)
                or re.search(
                    r"\b(?:(?<!no )more than|greater than|over|starting at|as low as|at least|"
                    r"whether|(?:may|might) be|due today(?: is)?)$",
                    before,
                )
            ):
                return False
            if re.match(
                r"(?:replacement )?(?:is not|isn't) (?:possible|available)\b", after
            ):
                return False
            # "Shipping is free" leaves the total open. "Total including
            # shipping is $0" gives the price of the entire replacement.
            if OTHER_OBJECT.match(after) or before.endswith(("-", "feel")):
                continue
            if OTHER_SUBJECT.search(before) and not INCLUSIVE_TOTAL.search(before):
                continue
            found = True
    return found
