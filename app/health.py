"""
Source health.

A simple shared list of problems found during one run, such as a feed that couldn't
be read or videos that had no transcript. The daily email shows them at the bottom,
so a broken source never fails silently.
"""

issues: list[str] = []


def report(message: str) -> None:
    """Record one problem (shown in the email) and print it (shown in the logs)."""
    issues.append(message)
    print(f"  ⚠️ {message}")


def describe_error(error: Exception) -> str:
    """A short, readable error, e.g. '403 Forbidden' instead of a long message with URLs."""
    response = getattr(error, "response", None)
    if response is not None and getattr(response, "status_code", None):
        return f"{response.status_code} {response.reason or ''}".strip()
    return type(error).__name__