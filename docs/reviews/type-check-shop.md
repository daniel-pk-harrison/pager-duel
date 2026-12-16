# Strict type checks for shop/

Claude wrote the change, and two fresh sessions reviewed it and checked the review.
The reports are shortened here.

## Review

No findings.
The change adds `shop` to the list of folders pyright checks and leaves the strict settings alone.
CI and the pre-push hook both run `uv run pyright` without naming folders, so both pick it up.
The branch passes with no errors.

## Check

Confirmed in a new clone, with a type error planted at the end of `shop/standin/server.py`:

```text
this branch: error: Type "Literal['not an int']" is not assignable to declared type "int" (reportAssignmentType)
main:        0 errors, 0 warnings, 0 informations
```

## Response

Nothing to fix.
