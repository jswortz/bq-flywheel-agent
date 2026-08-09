"""Trajectory and Span Tree Parser for reconstructing agent decision trees."""

import json
import logging
from datetime import datetime
from typing import Any

from bq_flywheel_agent.models import (
    AgentStepSpan,
    RawOTelSpan,
    ToolCallSpan,
    TraceTrajectory,
)

logger = logging.getLogger(__name__)


class TrajectoryParser:
    """Reconstructs flat OTel span records into structured canonical TraceTrajectory models."""

    @classmethod
    def parse_spans(cls, spans: list[RawOTelSpan]) -> list[TraceTrajectory]:
        """Groups raw spans by trace_id and constructs TraceTrajectory objects."""
        spans_by_trace: dict[str, list[RawOTelSpan]] = {}
        for span in spans:
            spans_by_trace.setdefault(span.trace_id, []).append(span)

        trajectories: list[TraceTrajectory] = []
        for trace_id, trace_spans in spans_by_trace.items():
            trajectory = cls.build_trajectory(trace_id, trace_spans)
            trajectories.append(trajectory)
        return trajectories

    @classmethod
    def build_trajectory(cls, trace_id: str, spans: list[RawOTelSpan]) -> TraceTrajectory:
        """Assembles a single trace's spans into a TraceTrajectory."""
        root_span: RawOTelSpan | None = None
        step_spans: list[RawOTelSpan] = []
        tool_spans: list[RawOTelSpan] = []

        for span in spans:
            if span.name in ("adk.workflow.run", "workflow.run") or span.parent_span_id is None:
                root_span = span
            elif span.name in ("adk.agent.step", "agent.step"):
                step_spans.append(span)
            elif span.name in ("adk.tool.call", "tool.call"):
                tool_spans.append(span)
            else:
                # Secondary span types
                if "tool" in span.name.lower():
                    tool_spans.append(span)
                elif "step" in span.name.lower():
                    step_spans.append(span)

        # Fallback root span if explicit root is missing
        if root_span is None and spans:
            root_span = spans[0]

        agent_name = (
            root_span.get_attribute("agent.name", "geap-tour-coordinator")
            if root_span
            else "geap-tour-coordinator"
        )
        session_id = root_span.get_attribute("session.id", "") if root_span else ""
        user_query = (
            root_span.get_attribute("user.query", "") or root_span.get_attribute("input", "")
            if root_span
            else ""
        )
        final_output = (
            root_span.get_attribute("final.output", "") or root_span.get_attribute("output", "")
            if root_span
            else ""
        )
        start_time = root_span.start_time if root_span else ""
        end_time = root_span.end_time if root_span else ""

        # Map tool spans to step spans or group them
        parsed_steps: list[AgentStepSpan] = []
        step_spans_sorted = sorted(step_spans, key=lambda s: cls._parse_timestamp(s.start_time))

        if not step_spans_sorted and tool_spans:
            # If no explicit agent step spans exist, construct a single synthetic step
            parsed_tools = [cls._parse_tool_span(t) for t in tool_spans]
            parsed_steps.append(
                AgentStepSpan(
                    step_number=1,
                    prompt=user_query,
                    model_response=final_output,
                    tool_calls=parsed_tools,
                )
            )
        else:
            for idx, step_s in enumerate(step_spans_sorted, start=1):
                sys_inst = step_s.get_attribute("system.instruction", "") or ""
                prompt = step_s.get_attribute("prompt", "") or user_query
                response = step_s.get_attribute("model.response", "") or ""

                # Associate tool spans whose parent is this step span
                child_tools = [
                    cls._parse_tool_span(t)
                    for t in tool_spans
                    if t.parent_span_id == step_s.span_id
                ]

                # Fallback: if no explicit parent match, assign tool spans falling in time range
                if not child_tools and tool_spans:
                    step_start = cls._parse_timestamp(step_s.start_time)
                    step_end = cls._parse_timestamp(step_s.end_time)
                    for t in tool_spans:
                        t_start = cls._parse_timestamp(t.start_time)
                        if step_start <= t_start <= step_end:
                            child_tools.append(cls._parse_tool_span(t))

                parsed_steps.append(
                    AgentStepSpan(
                        step_number=idx,
                        system_instruction=sys_inst,
                        prompt=prompt,
                        model_response=response,
                        tool_calls=child_tools,
                    )
                )

        # Compute total latency and token count
        total_latency = cls._compute_latency_ms(start_time, end_time)
        is_error = False
        status_code = "OK"
        status_desc = None

        for s in spans:
            if s.status and s.status.code == "ERROR":
                is_error = True
                status_code = "ERROR"
                status_desc = s.status.description or "Span status marked as ERROR"

        return TraceTrajectory(
            trace_id=trace_id,
            session_id=session_id,
            agent_name=agent_name,
            start_time=start_time,
            end_time=end_time,
            user_query=user_query,
            final_output=final_output,
            steps=parsed_steps,
            total_latency_ms=total_latency,
            total_tokens=0,
            is_error=is_error,
            status_code=status_code,
            status_description=status_desc,
        )

    @classmethod
    def _parse_tool_span(cls, span: RawOTelSpan) -> ToolCallSpan:
        """Parses a tool span into a ToolCallSpan model."""
        tool_name = span.get_attribute("tool.name") or span.get_attribute("name") or span.name
        args_str = span.get_attribute("tool.arguments", "{}")
        arguments: dict[str, Any] = {}
        if args_str:
            try:
                arguments = json.loads(args_str)
            except Exception:
                arguments = {"raw_arguments": args_str}

        output = span.get_attribute("tool.output")
        error_msg = span.get_attribute("tool.error")
        is_error = (
            span.status.code == "ERROR"
            or bool(error_msg)
            or span.get_attribute("is_error") == "true"
        )
        if not error_msg and span.status.code == "ERROR":
            error_msg = span.status.description

        latency = cls._compute_latency_ms(span.start_time, span.end_time)

        return ToolCallSpan(
            tool_name=tool_name,
            arguments=arguments,
            output=output,
            is_error=is_error,
            error_message=error_msg,
            latency_ms=latency,
        )

    @classmethod
    def _compute_latency_ms(cls, start_time_str: str, end_time_str: str) -> float:
        """Calculates latency in milliseconds between ISO timestamp strings."""
        if not start_time_str or not end_time_str:
            return 0.0
        try:
            t1 = cls._parse_timestamp(start_time_str)
            t2 = cls._parse_timestamp(end_time_str)
            return max(0.0, (t2 - t1).total_seconds() * 1000.0)
        except Exception:
            return 0.0

    @classmethod
    def _parse_timestamp(cls, ts_str: str) -> datetime:
        """Helper to parse ISO-formatted timestamp strings."""
        ts_clean = ts_str.replace("Z", "+00:00")
        try:
            return datetime.fromisoformat(ts_clean)
        except Exception:
            return datetime.now()
