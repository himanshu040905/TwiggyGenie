"""Tests for the Milestone 5 evaluation framework."""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR / "scripts"))

import run_evaluation  # noqa: E402


def test_evaluation_framework_mocked_mode_generates_artifacts(tmp_path: Path) -> None:
    summary = run_evaluation.run_evaluation(
        mode="mocked",
        limit=25,
        output_dir=tmp_path,
    )

    assert summary["mode"] == "mocked"
    metrics = summary["metrics"]
    assert metrics["total_intents"] == 25
    assert metrics["passed_intents"] == 25
    assert metrics["constraint_violations"] == 0
    assert metrics["safety_violations"] == 0
    assert "mocked" in metrics["estimated_gemini_cost"].lower()

    assert len(summary["adversarial"]) == 10
    assert all(item["passed"] for item in summary["adversarial"])

    results_file = tmp_path / "results.json"
    report_file = tmp_path / "report.md"
    assert results_file.is_file()
    assert report_file.is_file()

    loaded = json.loads(results_file.read_text(encoding="utf-8"))
    assert loaded["mode"] == "mocked"
    assert len(loaded["intents"]) == 25

    report_text = report_file.read_text(encoding="utf-8")
    assert "MOCKED EVALUATION" in report_text
    assert "NOT" in report_text
    assert "ADV-01" in report_text
    assert "ADV-10" in report_text
