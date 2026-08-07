"""Unit tests for PIIRedactor guardrail utility."""

from bq_flywheel_agent.ingester.redactor import PIIRedactor


def test_redact_email():
    text = "User email is john.doe@example.com in prompt."
    redacted = PIIRedactor.redact_text(text)
    assert "john.doe@example.com" not in redacted
    assert "[REDACTED_EMAIL]" in redacted


def test_redact_phone_and_ssn():
    text = "Call 555-123-4567 or verify SSN 123-45-6789."
    redacted = PIIRedactor.redact_text(text)
    assert "555-123-4567" not in redacted
    assert "123-45-6789" not in redacted
    assert "[REDACTED_PHONE]" in redacted
    assert "[REDACTED_SSN]" in redacted


def test_redact_bearer_token():
    text = "Authorization: bearer eyJhbGciOiJIUzI1NiJ9.test"
    redacted = PIIRedactor.redact_text(text)
    assert "eyJhbGciOiJIUzI1NiJ9" not in redacted
    assert "[REDACTED_TOKEN]" in redacted


def test_redact_nested_dict():
    data = {
        "user": {"email": "alice@test.org"},
        "logs": ["phone: 800-555-0199", "clean message"],
    }
    redacted = PIIRedactor.redact_data(data)
    assert redacted["user"]["email"] == "[REDACTED_EMAIL]"
    assert "[REDACTED_PHONE]" in redacted["logs"][0]
