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
    """A short, readable error, e.g. '403 Forbidden' or '503 UNAVAILABLE' instead of a long message.

    Different libraries store the error code in different places (requests uses response.reason,
    Gemini's library uses error.code and error.status), so this checks each one. It never
    raises an error itself, because it runs while another error is already being handled.
    """
    try:
        response = getattr(error, "response", None)
        code = getattr(error, "code", None) or getattr(response, "status_code", None)
        reason = (
            getattr(error, "status", None)
            or getattr(response, "reason", None)
            or getattr(response, "reason_phrase", None)
        )
        if isinstance(code, int):
            return f"{code} {reason or ''}".strip()
    except Exception:
        pass
    return type(error).__name__