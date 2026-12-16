# Two hosted models: Opus 5.5 and Sonnet 5.5

The owner decided that both Claude models play. Claude wrote the change, and two fresh sessions reviewed it and checked the review.
The reports are shortened here.

## Review

The arithmetic is right: on call costs $0.80 + $0.40 on every outage, and breaking costs ($0.80 + $0.40) / 4 on average, which gives $1.50.
The pilot's 20 outages split evenly between four breaker models.
Every other mention in the north star, the design, the milestone 1 plan and the code fits two hosted models.

Three findings, none blocking:

1. `AGENTS.md` still says "the hosted model". Beside two models, its two keys could be read as one key for each.
2. The last table in `docs/design.md` says section 11 settles how the hosted matches fit the cap. That section holds only the estimates and the cap itself.
3. "About $1.50 an outage" leaves out hosted breaks that are rejected or repeated. Those cost a side too.

## Check

1. Confirmed, minor. "Used in that order" lowers the risk but does not remove it.
2. Confirmed, minor. Section 13 decides the final run's size, in the committed final-run spec.
3. Confirmed, minor. $1.50 is the lowest cost of a counted outage. Spending is recorded and capped per call, so nothing can overspend because of it.

## Response

All three are fixed in the wording.
No behavior changed, so there is no new test.
