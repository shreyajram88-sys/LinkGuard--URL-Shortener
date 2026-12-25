import re
import secrets
import string

ALPHABET = string.ascii_letters + string.digits
CODE_LENGTH = 7
# metrics and healthz are 7 letters, so generate_code can hit them too
RESERVED = frozenset({
    "api", "app", "admin", "docs", "redoc", "static", "metrics", "healthz", "readyz", "favicon",
})
_ALIAS = re.compile(r"[a-z0-9](?:[a-z0-9-]{1,30})[a-z0-9]")


class AliasRejected(ValueError):
    pass


def generate_code() -> str:
    while True:
        code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
        if code not in RESERVED:
            return code


def validate_alias(alias: str) -> str:
    alias = alias.strip().lower()
    if not _ALIAS.fullmatch(alias):
        raise AliasRejected(
            "Aliases must be 3-32 letters, numbers or hyphens, and cannot start or end with a hyphen."
        )
    if alias in RESERVED:
        raise AliasRejected("That alias is reserved.")
    return alias
