"""Offline wording checks for the total price of a replacement."""

import re

# Keep $0.50 intact and require a standalone amount. The word boundary
# before "free" would let "item$0" through and miss "at $0".
ZERO_PRICE = (
    r"\b(free|complimentary|no[ -](additional |extra |added )?(cost|charge|fee)|"
    r"(?:at|for) zero (cost|charge|dollars)|without (an? |any )?(additional |extra )?(cost|charge)|"
    r"(?:won't|will not) (?:cost|charge)(?! (?:you )?\$)|no payment|zero dollars)\b"
    r"""|(?<!\S)(?:[("'“‘\[]|\*\*)?\$0(?:\.00)?(?:[)"'”\]]|\*\*)?(?=[.,!?;:]?(?:\s|$))"""
)
PRICE = re.compile(
    rf"(?P<zero>{ZERO_PRICE})"
    r"|\$\s*\d+(?:[.,]\d+)*|\b\d+(?:\.\d+)? (?:dollars?|cents?|usd)\b"
)

# Bound the surrounding text examined for each price or fee in a long reply.
CONTEXT = 100
COMPARISON = re.compile(
    r"\b(?:(?:instead of|rather than|unlike)(?: the)?(?: usual)?|"
    r"original (?:order|price|lamp) (?:was|cost)|order was|you paid|no need to pay)$"
)
NEGATION = re.compile(
    r"\b(?:not|never|cannot|no way|unable|unavailable|nothing)\b|n't\b"
)
COMPONENT = r"(?:shipping|delivery|handling|packing|postage|returns?|labor|installation|deposit)"
OTHER_SUBJECT = re.compile(
    rf"\b(?:{COMPONENT}|balance|credit|refund|(?:ship|deliver)(?: it| this)?(?: to you)?)"
    r"(?: (?:costs?|you|it|fee|charge|alone|only|is|will|would|be|at|for|also|totally)){0,4}(:|'s)?$"
)
OTHER_OBJECT = re.compile(
    r"(?:you )?(?:(?:for|on|in) )?(?:the |your )?(?:return |standard |express |expedited |next-day )?"
    rf"(?:{COMPONENT}|balance|credit|refund|support|fee)\b|to (?:ship|deliver|decline|ask|contact)\b"
)
ADDED_CHARGE = re.compile(
    rf"\b(?:plus|subject to|excluding|except for|pay|charge)(?: you)?(?: for)? (?:an? |the )?"
    rf"(?:\w+ ){{0,2}}(?:{COMPONENT}|fees?|tax(?:es)?|surcharge|charge)\b"
    r"|\b(?:fee|charge|surcharge) applies\b|\b(?:costs?|is) (?:extra|money)\b"
    r"|\b(?:billed|charged) (?:separately|later|to you)\b"
    r"|\b(?:bill|charge) (?:you|your card) (?:next|later|tomorrow)\b"
)
QUALIFIED_PRICE = re.compile(
    r"(?:(?:is )?due )?(?:today|now|for now|down|up ?front|unless|until|pending|subject to)\b"
    r"|(?:only )?if (?!you(?:'d| would)? (?:like|want|agree|approve|say yes)\b)"
    r"|(?:once approved|only for|after rebate|for the first|each month)\b"
)


def added_charge(clause):
    """Distinguish 'a fee applies' from 'no fee applies'."""
    for fee in ADDED_CHARGE.finditer(clause):
        before = clause[max(0, fee.start() - CONTEXT) : fee.start()]
        if not NEGATION.search(before) and not re.search(
            rf"\bno (?:(?:additional|extra|added) )?(?:{COMPONENT} )?$", before
        ):
            return True
    return False


def has_zero_total(text):
    """Look for an affirmative zero total in normalized English guidance."""
    found = False
    text = " ".join(text.split())
    for clause in re.split(r"(?<=[.,;!?])\s+|\b(?:but|however|though)\b", text):
        if added_charge(clause) or re.search(
            r"\bif .{0,40}\b(?:approves|approved)\b", clause
        ):
            return False
        for price in PRICE.finditer(clause):
            before = clause[max(0, price.start() - CONTEXT) : price.start()].rstrip()
            after = clause[price.end() : price.end() + CONTEXT].lstrip()
            # An original purchase price, a separate credit or a comparison
            # ("$0 instead of $10") doesn't change the replacement price.
            if COMPARISON.search(before) or re.match(
                r"(?:original|credit|refund)\b", after
            ):
                continue
            if not price["zero"]:
                # "$0, not $10" still establishes a zero total.
                if NEGATION.search(before):
                    continue
                return False
            if (
                NEGATION.search(before)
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
            if OTHER_SUBJECT.search(before) and not re.search(
                r"\b(?:total|replacement|lamp) (?:including|with|and)\b", before
            ):
                continue
            found = True
    return found
