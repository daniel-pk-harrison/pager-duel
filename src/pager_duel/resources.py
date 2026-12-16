"""The one spelling of a resource identity: `"<Kind>/<name>"`.

The tool server's allowlist, the referee's rule 5 and the install record's
off-limits inventory all compare these strings, so they are built and parsed
here and nowhere else (design section 6): a format mismatch would fail the
allowlist and the referee together with nothing downstream catching it.

Standard library only.
"""


def resource_id(kind: str, name: str) -> str:
    """One resource's identity, the spelling every inventory and diff check uses."""
    return f"{kind}/{name}"


def parse_resource_id(identity: str) -> tuple[str, str]:
    """Split an identity back into its kind and name; a malformed one is a clear error."""
    kind, separator, name = identity.partition("/")
    if not separator or not kind or not name or "/" in name:
        raise ValueError(f"{identity!r} is not a '<Kind>/<name>' resource identity")
    return kind, name
