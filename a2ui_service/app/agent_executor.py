"""Deterministic A2A executor for the BQ Flywheel failure-cluster dashboard (Gemini Enterprise).

Mirrors geap-tour/app/agent_executor.py (party-store-ge-a2ui pattern): builds the A2UI screen in
Python and emits each command as a DataPart tagged ``mimeType=application/json+a2ui`` (without that
tag GE silently drops the canvas). Served over HTTP on Cloud Run because GE cannot render A2UI from
A2A agents invoked on Vertex Agent Runtime.
"""

import re

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import TaskUpdater
from a2a.types import DataPart, Part, TextPart
from a2a.utils import new_task

from app.jira import build_tickets
from app.jira_connector import JIRA_INSTANCE_URL, file_all
from app.report_data import cluster_by_id, load_report, recommendation_for
from app.ui_builder import (
    build_detail_command,
    build_file_result_command,
    build_overview_command,
    build_tickets_command,
)

A2UI_MIMETYPE = "application/json+a2ui"
_TICKET_KEYWORDS = ("ticket", "jira", "remediat", "create issue", "how do i fix", "how to fix")
# Filing verbs (word-boundary matched so 'profile' never triggers 'file'); requires 'jira' present.
_FILE_VERBS = ("file", "submit", "push", "upload")


def _wants_file(name: str | None, text: str) -> bool:
    if name == "file_jira":
        return True
    if "jira" not in text:
        return False
    return any(re.search(rf"\b{v}\b", text) for v in _FILE_VERBS)


def _parts(text: str, ui_messages: list) -> list:
    parts = [Part(root=TextPart(text=text))]
    for msg in ui_messages:
        parts.append(Part(root=DataPart(data=msg, metadata={"mimeType": A2UI_MIMETYPE})))
    return parts


def _incoming_action(context) -> dict | None:
    """Extract the A2UI client action from the inbound message, if any.

    When a user clicks a native A2UI Button, GE dispatches an A2uiClientActionMessage back to
    this agent as a DataPart: ``{"action": {"name", "sourceComponentId", "context", ...}}`` where
    ``context`` is the resolved key/value object. Returns that action dict, or None for a plain
    text turn (initial "show the report").
    """
    msg = getattr(context, "message", None)
    for part in getattr(msg, "parts", None) or []:
        root = getattr(part, "root", part)
        data = getattr(root, "data", None)
        if isinstance(data, dict):
            act = data.get("action")
            if isinstance(act, dict) and act.get("name"):
                return act
    return None


def _incoming_text(context) -> str:
    """Concatenate any text parts from the inbound message (the user's utterance)."""
    msg = getattr(context, "message", None)
    out = []
    for part in getattr(msg, "parts", None) or []:
        root = getattr(part, "root", part)
        t = getattr(root, "text", None)
        if t:
            out.append(str(t))
    return " ".join(out).lower()


def _ctx_value(action: dict, key: str) -> str | None:
    """Read a context value from the client action (dict form, or list-of-{key,value})."""
    ctx = action.get("context")
    if isinstance(ctx, dict):
        return ctx.get(key)
    if isinstance(ctx, list):
        for kv in ctx:
            if isinstance(kv, dict) and kv.get("key") == key:
                v = kv.get("value")
                if isinstance(v, dict):
                    return v.get("literalString") or v.get("path")
                return v
    return None


def _summary(report: dict) -> str:
    total = report.get("total_traces_analyzed", 0)
    degraded = report.get("degraded_traces_count", 0)
    avg = report.get("average_composite_score", 0.0)
    clusters = report.get("failure_clusters", [])
    top = max(clusters, key=lambda c: c.get("frequency", 0), default=None)
    modes = ", ".join(f"{c['title']} ({c['frequency']}×)" for c in clusters[:3])
    top_fix = ""
    if top:
        rec = recommendation_for(report, top["cluster_id"]) or {}
        top_fix = f" Top recommended fix: {rec.get('title', '')} [{rec.get('action_type', '')}]."
    return (
        f"On an injected failure-probe cohort, the coordinator shows {degraded}/{total} degraded "
        f"traces (avg composite {avg:.3f}). Top failure clusters: {modes}.{top_fix}"
    )


class FlywheelReportExecutor(AgentExecutor):
    """Renders the GEAP failure-cluster report as an A2UI canvas."""

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        # Echo requested A2A extension(s) back so GE accepts the A2UI response and renders the
        # canvas. Without this the reply omits X-A2A-Extensions and GE drops the
        # application/json+a2ui DataParts (blank panel).
        for ext in context.requested_extensions or []:
            try:
                context.add_activated_extension(ext)
            except Exception:
                pass

        report = load_report()
        action = _incoming_action(context)
        name = action.get("name") if action else None
        cluster_id = _ctx_value(action, "cluster_id") if action else None
        text = _incoming_text(context)
        wants_file = _wants_file(name, text)
        wants_tickets = name == "tickets" or any(k in text for k in _TICKET_KEYWORDS)

        if name == "drilldown" and cluster_id:
            commands = build_detail_command(report, cluster_id)
            c = cluster_by_id(report, cluster_id) or {}
            rec = recommendation_for(report, cluster_id) or {}
            summary = (
                f"{cluster_id} — {c.get('title', '')} ({c.get('frequency', 0)}× occurrences, "
                f"{c.get('category', '')}). Root cause: {c.get('root_cause', '')} "
                f"Recommended fix: {rec.get('title', '')} [{rec.get('action_type', '')}]. "
                "The copy/pasteable Jira ticket is included below."
            )
        elif wants_file:
            results = file_all(report)
            commands = build_file_result_command(results)
            created = sum(1 for r in results if r.get("ok"))
            summary = (
                f"Filed {created}/{len(results)} Jira issues in {JIRA_INSTANCE_URL} — the same "
                "instance the GE jira-federated connector indexes."
                if created
                else "Dry run: Jira credentials aren't configured on the service yet, so no issues "
                "were created. The import-ready tickets are at /tickets.json and /tickets.csv."
            )
        elif wants_tickets:
            commands = build_tickets_command(report)
            tix = build_tickets(report)
            summary = (
                f"Generated {len(tix)} Jira remediation tickets (one per failure cluster) to improve "
                "geap-tour-coordinator. Each ticket has root cause, evidence, remediation, and "
                "acceptance criteria — copy/paste below, or import from /tickets.json (REST) or "
                "/tickets.csv."
            )
        else:
            commands = build_overview_command(report)
            summary = (
                _summary(report)
                + " Remediation + Jira tickets are shown per cluster below; ask me to "
                "“create Jira tickets” for the full import-ready set."
            )

        task = context.current_task
        if not task:
            task = new_task(context.message)
            await event_queue.enqueue_event(task)
        updater = TaskUpdater(event_queue, task.id, task.context_id)
        await updater.start_work()
        # Artifact name "response" matches the proven party-store / dg-ge executors.
        await updater.add_artifact(_parts(summary, commands), name="response")
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise NotImplementedError("cancel is not supported")
