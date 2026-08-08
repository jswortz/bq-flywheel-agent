"""PII and PHI Redaction Guardrail for BQ Flywheel Agent."""

import re
from typing import Any


class PIIRedactor:
    """Utility class to sanitize sensitive PII/PHI and credential tokens from trace payloads."""

    EMAIL_REGEX = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", re.IGNORECASE)
    PHONE_REGEX = re.compile(r"\(?\b[0-9]{3}\)?[-. ]?[0-9]{3}[-. ]?[0-9]{4}\b")
    SSN_REGEX = re.compile(r"\b[0-9]{3}-[0-9]{2}-[0-9]{4}\b")
    CREDIT_CARD_REGEX = re.compile(
        r"\b(?:4[0-9]{12}(?:[0-9]{3})?|5[1-5][0-9]{14}|3[47][0-9]{13})\b"
    )
    BEARER_TOKEN_REGEX = re.compile(
        r"(bearer\s+[a-zA-Z0-9._~+/-]+=*|api[_-]?key[\s:=]+['\"]?[a-zA-Z0-9_\-]{16,}['\"]?)",
        re.IGNORECASE,
    )

    @classmethod
    def redact_text(cls, text: str) -> str:
        """Redacts sensitive patterns from a raw text string."""
        if not text:
            return text

        redacted = text
        redacted = cls.EMAIL_REGEX.sub("[REDACTED_EMAIL]", redacted)
        redacted = cls.PHONE_REGEX.sub("[REDACTED_PHONE]", redacted)
        redacted = cls.SSN_REGEX.sub("[REDACTED_SSN]", redacted)
        redacted = cls.CREDIT_CARD_REGEX.sub("[REDACTED_CARD]", redacted)
        redacted = cls.BEARER_TOKEN_REGEX.sub("[REDACTED_TOKEN]", redacted)
        return redacted

    @classmethod
    def redact_data(cls, data: Any) -> Any:
        """Recursively redacts dictionary, list, or string data structures."""
        if isinstance(data, str):
            return cls.redact_text(data)
        elif isinstance(data, dict):
            return {key: cls.redact_data(val) for key, val in data.items()}
        elif isinstance(data, list):
            return [cls.redact_data(item) for item in data]
        return data
