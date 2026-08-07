"""ETL bridge: normalize live coordinator telemetry into the PRD span table.

The deployed coordinator's OpenTelemetry telemetry lands in
``geap_workshop_logs.gen_ai_client_inference_operation_details_*`` (per-day tables with
flattened ``labels.gen_ai_*`` columns), a different shape from the BQ Flywheel Agent's
canonical analysis table ``geap_telemetry.otel_spans_v1`` (OTel span-tree rows).

This script reads recent coordinator inference operations, reconstructs one trajectory per
``gen_ai_conversation_id`` (root ``adk.workflow.run`` span + ``adk.tool.call`` child spans
parsed from the model's function-call parts), and streams normalized spans into
``otel_spans_v1`` so the flywheel can analyze real (simulated or production) coordinator
traffic with the same pipeline used for the PRD dataset.

Best-effort: the ``gen_ai_*`` message JSON shape varies by SDK/instrumentation version, so
parsing is defensive. Usage:
    uv run python scripts/etl_coordinator_traces.py [--days 3] [--dry-run]
"""

import argparse
import json
import os

PROJECT = os.environ.get(
    "GCP_PROJECT_ID", os.environ.get("GOOGLE_CLOUD_PROJECT", "wortz-project-352116")
)
SRC_DATASET = os.environ.get("BQ_EVAL_DATASET", "geap_workshop_logs")
DST_TABLE = f"{PROJECT}.geap_telemetry.otel_spans_v1"
AGENT_NAME = "geap-tour-coordinator"


def _loads(val):
    if not val:
        return None
    try:
        return json.loads(val)
    except (TypeError, ValueError):
        return None


def _text_of(messages) -> str:
    """Flatten a gen_ai message list into plain text (defensive across shapes)."""
    out = []
    for m in messages or []:
        parts = m.get("parts") if isinstance(m, dict) else None
        for p in parts or []:
            if isinstance(p, dict) and p.get("text"):
                out.append(str(p["text"]))
        if isinstance(m, dict) and isinstance(m.get("content"), str):
            out.append(m["content"])
    return " ".join(out).strip()


def _tool_calls(messages) -> list[dict]:
    """Extract function-call parts (tool_name, arguments, error) from output messages."""
    calls = []
    for m in messages or []:
        for p in (m.get("parts") if isinstance(m, dict) else None) or []:
            fc = p.get("function_call") if isinstance(p, dict) else None
            if fc and fc.get("name"):
                calls.append({"name": fc["name"], "args": fc.get("args") or {}, "error": None})
            fr = p.get("function_response") if isinstance(p, dict) else None
            if fr and calls:
                resp = fr.get("response") or {}
                err = resp.get("error") if isinstance(resp, dict) else None
                if err:
                    calls[-1]["error"] = str(err)
    return calls


def build_spans(rows) -> list[dict]:
    """Group inference rows by conversation and build otel_spans_v1 rows."""
    convs: dict[str, list] = {}
    for r in rows:
        convs.setdefault(r["conv"] or r["spanId"], []).append(r)

    span_rows = []
    for conv, items in convs.items():
        items.sort(key=lambda x: x["timestamp"])
        first, last = items[0], items[-1]
        trace_id = f"tr-live-{conv[:16]}"
        user_query = _text_of(_loads(first["inp"]))
        final_output = _text_of(_loads(last["outp"])) or "(no final text)"
        had_error = any(r["has_error"] for r in items)
        root_id = f"sp-root-{conv[:12]}"
        span_rows.append(
            {
                "trace_id": trace_id,
                "span_id": root_id,
                "parent_span_id": None,
                "name": "adk.workflow.run",
                "kind": "INTERNAL",
                "start_time": first["timestamp"],
                "end_time": last["timestamp"],
                "attributes": [
                    {"key": "agent.name", "value": AGENT_NAME},
                    {"key": "session.id", "value": conv},
                    {"key": "user.query", "value": user_query[:2000]},
                    {"key": "final.output", "value": final_output[:2000]},
                ],
                "events": [],
                "status": {"code": "ERROR" if had_error else "OK", "description": None},
            }
        )
        idx = 0
        for r in items:
            for tc in _tool_calls(_loads(r["outp"])):
                idx += 1
                is_err = bool(tc["error"])
                span_rows.append(
                    {
                        "trace_id": trace_id,
                        "span_id": f"sp-tool-{conv[:8]}-{idx}",
                        "parent_span_id": root_id,
                        "name": "adk.tool.call",
                        "kind": "INTERNAL",
                        "start_time": r["timestamp"],
                        "end_time": r["timestamp"],
                        "attributes": [
                            {"key": "tool.name", "value": str(tc["name"])},
                            {"key": "tool.arguments", "value": json.dumps(tc["args"])[:2000]},
                            {
                                "key": "tool.error",
                                "value": str(tc["error"])[:2000] if is_err else "",
                            },
                        ],
                        "events": [],
                        "status": {
                            "code": "ERROR" if is_err else "OK",
                            "description": tc["error"] if is_err else None,
                        },
                    }
                )
    return span_rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    from google.cloud import bigquery

    client = bigquery.Client(project=PROJECT)
    since = f"FORMAT_DATE('%Y%m%d', DATE_SUB(CURRENT_DATE(), INTERVAL {args.days} DAY))"
    query = f"""
        SELECT
            CAST(timestamp AS STRING) AS timestamp,
            labels.gen_ai_conversation_id AS conv,
            spanId,
            labels.gen_ai_agent_name AS agent,
            labels.gen_ai_input_messages AS inp,
            labels.gen_ai_output_messages AS outp,
            ARRAY_LENGTH(errorGroups) > 0 AS has_error
        FROM `{PROJECT}.{SRC_DATASET}.gen_ai_client_inference_operation_details_*`
        WHERE _TABLE_SUFFIX >= {since}
        ORDER BY timestamp
    """
    rows = [dict(r) for r in client.query(query).result()]
    print(f"Read {len(rows)} coordinator inference rows from {SRC_DATASET}.")
    span_rows = build_spans(rows)
    print(
        f"Built {len(span_rows)} normalized spans "
        f"({len({s['trace_id'] for s in span_rows})} trajectories)."
    )

    if args.dry_run:
        print(json.dumps(span_rows[:2], indent=2))
        return
    if not span_rows:
        print("Nothing to insert.")
        return
    errors = client.insert_rows_json(DST_TABLE, span_rows)
    if errors:
        print("Insert errors:", errors[:3])
    else:
        print(f"Inserted {len(span_rows)} spans into {DST_TABLE}. Re-run the flywheel to analyze.")


if __name__ == "__main__":
    main()
