#!/usr/bin/env bash
#
# Repeatable BQ Flywheel failure-cluster report from real BigQuery OTel traces.
#
# Queries the configured OTel span table (default: geap_telemetry.otel_spans_v1) for the
# target coordinator agent, scores each trajectory with the Gemini LLM-as-a-judge
# (temperature 0.0), groups failures into GEAP semantic clusters, and writes:
#   - flywheel_evaluation_report.md
#   - flywheel_evaluation_report.json
#
# The failure clusters + recommendations are deterministic; only judge-scored composite
# values may vary within tolerance, and report_id/timestamp change each run by design.
#
# Usage:
#   ./scripts/generate_report.sh                 # real data, live judge, all-time
#   NO_LLM=1 ./scripts/generate_report.sh        # deterministic heuristic scoring (offline)
#
# Requires: uv, Application Default Credentials, and read access to the BQ table.
set -euo pipefail

cd "$(dirname "$0")/.."

ARGS=(run --export-json --all-time)
if [[ "${NO_LLM:-0}" == "1" ]]; then
  ARGS+=(--no-llm)
fi

exec uv run bq-flywheel "${ARGS[@]}"
