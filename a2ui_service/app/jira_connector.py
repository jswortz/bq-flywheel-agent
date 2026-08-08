"""Connector-backed Jira create-issue tool for the flywheel agent.

Interfaces with the same Jira Cloud instance the Gemini Enterprise **jira-federated** connector
federates (``https://jwortz.atlassian.net``), so issues created here are the same ones the
connector indexes + exposes via its ``create_issue``/``update_issue`` actions. This is the
external-A2A-agent path (the GE no-code route is to attach the connector's ``create_issue``
action to a GE agent; see README).

Filing is gated on credentials — set ``JIRA_EMAIL`` + ``JIRA_API_TOKEN`` (Atlassian API token)
and ``JIRA_PROJECT_KEY``. Without them, the tool returns a clear dry-run result rather than
failing, so the demo degrades gracefully.
"""

from __future__ import annotations

import base64
import os

from app.jira import build_tickets

# Defaults come from the GE jira-federated connector (dataConnector.params.instance_uri).
JIRA_INSTANCE_URL = os.environ.get("JIRA_INSTANCE_URL", "https://jwortz.atlassian.net").rstrip("/")
JIRA_EMAIL = os.environ.get("JIRA_EMAIL", "")
JIRA_API_TOKEN = os.environ.get("JIRA_API_TOKEN", "")
JIRA_PROJECT_KEY = os.environ.get("JIRA_PROJECT_KEY", "")
CONNECTOR = "jira-federated_1782320633397"


def is_configured() -> bool:
    return bool(JIRA_EMAIL and JIRA_API_TOKEN and JIRA_PROJECT_KEY)


def _issue_payload(ticket: dict, project_key: str) -> dict:
    """A safe Jira REST v2 create payload (fields that won't 400 on a standard project)."""
    # Convert the wiki-markup description to plain text for maximum compatibility.
    desc = ticket.get("description", "").replace("{code}", "").replace("h3. ", "")
    fields = {
        "project": {"key": project_key},
        "summary": ticket["summary"][:250],
        "issuetype": {"name": ticket.get("issue_type", "Task")},
        "description": desc,
        "labels": ticket.get("labels", []),
    }
    return {"fields": fields}


def create_issue(ticket: dict, project_key: str | None = None) -> dict:
    """Create a single Jira issue in the connector's instance. Returns a result dict."""
    key = project_key or JIRA_PROJECT_KEY
    if not (JIRA_EMAIL and JIRA_API_TOKEN and key):
        return {
            "ok": False,
            "status": "dry-run",
            "cluster_id": ticket.get("cluster_id"),
            "summary": ticket.get("summary"),
            "reason": (
                "Jira credentials not configured. Set JIRA_EMAIL, JIRA_API_TOKEN and "
                f"JIRA_PROJECT_KEY on the {CONNECTOR} instance ({JIRA_INSTANCE_URL})."
            ),
        }
    import requests

    auth = base64.b64encode(f"{JIRA_EMAIL}:{JIRA_API_TOKEN}".encode()).decode()
    try:
        r = requests.post(
            f"{JIRA_INSTANCE_URL}/rest/api/2/issue",
            json=_issue_payload(ticket, key),
            headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"},
            timeout=30,
        )
        if r.status_code in (200, 201):
            data = r.json()
            issue_key = data.get("key", "")
            return {
                "ok": True,
                "status": "created",
                "cluster_id": ticket.get("cluster_id"),
                "key": issue_key,
                "url": f"{JIRA_INSTANCE_URL}/browse/{issue_key}",
            }
        return {
            "ok": False,
            "status": f"error {r.status_code}",
            "cluster_id": ticket.get("cluster_id"),
            "reason": r.text[:300],
        }
    except Exception as e:  # pragma: no cover - network dependent
        return {
            "ok": False,
            "status": "exception",
            "cluster_id": ticket.get("cluster_id"),
            "reason": str(e)[:200],
        }


def file_all(report: dict, project_key: str | None = None) -> list[dict]:
    """Create one Jira issue per failure cluster via the connector's instance."""
    return [create_issue(t, project_key) for t in build_tickets(report)]
