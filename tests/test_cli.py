"""Integration tests for CLI entry point."""

import sys
from unittest.mock import patch

from bq_flywheel_agent.cli import main


def test_cli_mock_run(tmp_path):
    test_args = [
        "bq-flywheel",
        "run",
        "--mock",
        "--output-dir",
        str(tmp_path),
        "--export-json",
    ]
    with patch.object(sys, "argv", test_args):
        main()

    md_report = tmp_path / "flywheel_evaluation_report.md"
    json_report = tmp_path / "flywheel_evaluation_report.json"

    assert md_report.exists()
    assert json_report.exists()
    assert "# BQ Flywheel Evaluation & Optimization Report" in md_report.read_text(encoding="utf-8")
