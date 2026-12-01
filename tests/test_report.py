"""Tests for the run report and for how the CLI turns each edge case into a status."""

import json

import pytest

from tmdb_practicum.__main__ import main
from tmdb_practicum.models import Issue, IssueCode, PoolResult, Severity
from tmdb_practicum.report import build_report, run_status, write_report


def warning(code):
    return Issue(code, Severity.WARNING, "w")


def error(code):
    return Issue(code, Severity.ERROR, "e")


@pytest.mark.parametrize("issues, expected", [
    ([], "ok"),                                                       # rule 1
    ([warning(IssueCode.FALLBACK_USED)], "ok_with_warnings"),         # rule 2
    ([warning(IssueCode.FALLBACK_USED),
      warning(IssueCode.FEWER_THAN_TOP_N)], "ok_with_warnings"),      # rule 3
    ([warning(IssueCode.NO_RATED_MOVIES)], "no_results"),             # rule 4
    ([error(IssueCode.INVALID_YEAR)], "error"),
    ([error(IssueCode.AUTH_FAILED)], "error"),
    ([error(IssueCode.API_ERROR)], "error"),
    ([error(IssueCode.OUTPUT_ERROR)], "error"),
])
def test_every_issue_maps_to_a_status(issues, expected):
    assert run_status(issues) == expected


def test_report_records_issue_codes_and_pool_counts(tmp_path):
    pool = PoolResult(year=1888, movies=[], min_votes=50, qualified_count=3,
                      issues=[warning(IssueCode.FEWER_THAN_TOP_N)])
    report = build_report(year=1888, issues=pool.issues, pool=pool, api_calls=2)
    path = write_report(report, tmp_path)

    saved = json.loads(path.read_text())
    assert path.name == "run_report_1888.json"
    assert saved["status"] == "ok_with_warnings"
    assert saved["issues"][0]["code"] == "FEWER_THAN_TOP_N"
    assert saved["pool"]["met_min_votes"] == 3
    assert saved["api_calls"] == 2


def test_cli_invalid_year_writes_error_report_and_exits_1(tmp_path):
    assert main(["1700", "--output-dir", str(tmp_path)]) == 1
    saved = json.loads((tmp_path / "run_report_1700.json").read_text())
    assert saved["status"] == "error"
    assert saved["issues"][0]["code"] == "INVALID_YEAR"


def test_cli_missing_token_writes_auth_error_report(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.delenv("TMDB_TOKEN", raising=False)
    assert main(["2023", "--output-dir", str(tmp_path)]) == 1
    saved = json.loads((tmp_path / "run_report_2023.json").read_text())
    assert saved["issues"][0]["code"] == "AUTH_FAILED"
