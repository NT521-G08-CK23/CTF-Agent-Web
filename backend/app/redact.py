"""Redaction for everything the backend shows the UI (stdout lines, agent JSON log).

Same idea as dataset_evaluation.results.redact_text, but without its 500-char
cut-off (that one is meant for short error messages), plus exact removal of the
challenge's expected flag, which the backend knows privately.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

FLAG_RE = re.compile(r"(?i)(?:flag|ctf|picoctf)\{[^\r\n}]{0,256}\}")
API_KEY_RE = re.compile(r"(?i)\b(?:sk|rk|pk)-[a-z0-9_-]{12,}\b")
NAMED_SECRET_RE = re.compile(r"(?i)\b(api[_ -]?key|token|password|secret)\s*[:=]\s*[^\s,;]+")


def redact(text: str, secrets: Iterable[str] = ()) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[REDACTED_FLAG]")
    text = FLAG_RE.sub("[REDACTED_FLAG]", text)
    text = API_KEY_RE.sub("[REDACTED_API_KEY]", text)
    return NAMED_SECRET_RE.sub(r"\1=[REDACTED_SECRET]", text)


def redact_obj(value: Any, secrets: Iterable[str] = ()) -> Any:
    secrets = tuple(secrets)
    if isinstance(value, str):
        return redact(value, secrets)
    if isinstance(value, list):
        return [redact_obj(v, secrets) for v in value]
    if isinstance(value, dict):
        return {k: redact_obj(v, secrets) for k, v in value.items()}
    return value
