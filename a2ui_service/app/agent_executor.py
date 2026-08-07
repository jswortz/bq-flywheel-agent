"""Deterministic A2A executor for the BQ Flywheel failure-cluster dashboard (Gemini Enterprise).

Mirrors geap-tour/app/agent_executor.py (party-store-ge-a2ui pattern): builds the A2UI screen in
Python and emits each command as a DataPart tagged ``mimeType=application/json+a2ui`` (without that
tag GE silently drops the canvas). Served over HTTP on Cloud Run because GE cannot render A2UI from
A2A agents invoked on Vertex Agent Runtime.
"""

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import TaskUpdater
from a2a.types import DataPart, Part, TextPart
from a2a.utils import new_task

from app.report_data import load_report, recommendation_for
from app.ui_builder import build_flywheel_command

A2UI_MIMETYPE = "application/json+a2ui"


def _parts(text: str, ui_messages: list) -> list:
    parts = [Part(root=TextPart(text=text))]
    for msg in ui_messages:
        parts.append(Part(root=DataPart(data=msg, metadata={"mimeType": A2UI_MIMETYPE})))
    return parts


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
        f"The coordinator shows {degraded}/{total} degraded traces (avg composite {avg:.3f}). "
        f"Top failure clusters: {modes}.{top_fix}"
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
        commands = build_flywheel_command(report)
        summary = _summary(report)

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
