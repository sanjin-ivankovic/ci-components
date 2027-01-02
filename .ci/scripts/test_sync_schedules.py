"""Tests for sync_schedules.py against an in-memory GitLab."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import pytest

import sync_schedules as ss

FILE = """
timezone: Europe/Berlin
ref: main
schedules:
  - project: homelab/a
    description: GitHub Mirror
    cron: "0 4 * * *"
    variables:
      SCHEDULE_TYPE: mirror
  - project: homelab/b
    description: nightly
    cron: "0 3 * * *"
"""


class FakeGitLab:
    """Pipeline schedules keyed by project, served through the api() signature."""

    def __init__(self, schedules: dict[str, list[dict[str, Any]]]):
        self.schedules = schedules
        self.calls: list[tuple[str, str, dict[str, str] | None]] = []
        self.next_id = 100

    def __call__(self, path: str, method: str = "GET", fields: dict[str, str] | None = None) -> Any:
        self.calls.append((method, path, fields))
        path, _, query = path.partition("?")
        parts = path.split("/")
        project = parts[1].replace("%2F", "/")
        items = self.schedules.setdefault(project, [])
        if method == "GET" and len(parts) == 3:
            params = {k: int(v[0]) for k, v in parse_qs(query).items()}
            size, page = params.get("per_page", 20), params.get("page", 1)
            return items[(page - 1) * size:page * size]
        if method == "GET":
            return next(s for s in items if s["id"] == int(parts[3]))
        if method == "POST" and len(parts) == 3:
            self.next_id += 1
            items.append(dict(id=self.next_id, variables=[], cron_timezone=fields["cron_timezone"],
                              ref=fields["ref"], active=fields["active"] == "true",
                              description=fields["description"], cron=fields["cron"]))
            return items[-1]
        schedule = next(s for s in items if s["id"] == int(parts[3]))
        if len(parts) == 4:
            if method == "DELETE":
                items.remove(schedule)
            else:
                schedule.update(fields, active=fields.get("active", str(schedule["active"]).lower()) == "true")
            return {}
        key = parts[5] if len(parts) > 5 else fields["key"]
        variables = [v for v in schedule["variables"] if v["key"] != key]
        if method != "DELETE":
            variables.append({"key": key, "value": fields["value"]})
        schedule["variables"] = variables
        return {}


def live(id_: int, description: str, cron: str, variables: dict[str, str] | None = None,
         **over: Any) -> dict[str, Any]:
    base = {"id": id_, "description": description, "cron": cron, "cron_timezone": "Europe/Berlin",
            "ref": "refs/heads/main", "active": True,
            "variables": [{"key": k, "value": v} for k, v in (variables or {}).items()]}
    return dict(base, **over)


@pytest.fixture
def file(tmp_path: Path) -> Path:
    path = tmp_path / "schedules.yaml"
    path.write_text(FILE)
    return path


def in_sync() -> FakeGitLab:
    return FakeGitLab({
        "homelab/a": [live(1, "GitHub Mirror", "0 4 * * *", {"SCHEDULE_TYPE": "mirror"})],
        "homelab/b": [live(2, "nightly", "0 3 * * *")],
    })


def test_in_sync(file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert ss.main(["--file", str(file)], api=in_sync()) == 0
    assert "2 in sync" in capsys.readouterr().out


def test_drift_is_reported_not_applied(file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    gl = FakeGitLab({
        "homelab/a": [live(1, "GitHub Mirror", "5 4 * * *", {"SCHEDULE_TYPE": "rebuild", "X": "1"})],
        "homelab/b": [live(3, "old", "0 1 * * *")],
    })
    assert ss.main(["--file", str(file)], api=gl) == 2
    out = capsys.readouterr().out
    assert "update homelab/a 'GitHub Mirror': cron '5 4 * * *' -> '0 4 * * *'" in out
    assert "variable homelab/a 'GitHub Mirror': SCHEDULE_TYPE 'rebuild' -> 'mirror'" in out
    assert "variable homelab/a 'GitHub Mirror': X '1' -> None" in out
    assert "create homelab/b 'nightly'" in out
    assert "unlisted homelab/b 'old' (id 3)" in out
    assert all(method == "GET" for method, _, _ in gl.calls)


def test_apply_without_prune_keeps_unlisted(file: Path) -> None:
    gl = FakeGitLab({
        "homelab/a": [live(1, "GitHub Mirror", "5 4 * * *", {"X": "1"}, active=False)],
        "homelab/b": [live(3, "old", "0 1 * * *")],
    })
    assert ss.main(["--file", str(file), "--apply"], api=gl) == 0
    writes = [(m, p, f) for m, p, f in gl.calls if m != "GET"]
    assert ("PUT", "projects/homelab%2Fa/pipeline_schedules/1",
            {"cron": "0 4 * * *", "active": "true"}) in writes
    assert ("POST", "projects/homelab%2Fa/pipeline_schedules/1/variables",
            {"key": "SCHEDULE_TYPE", "value": "mirror"}) in writes
    assert ("DELETE", "projects/homelab%2Fa/pipeline_schedules/1/variables/X", None) in writes
    assert any(m == "POST" and p == "projects/homelab%2Fb/pipeline_schedules" for m, p, _ in writes)
    assert not any(m == "DELETE" and p.endswith("/pipeline_schedules/3") for m, p, _ in writes)


def test_apply_converges(file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    gl = FakeGitLab({
        "homelab/a": [live(1, "GitHub Mirror", "5 4 * * *", {"SCHEDULE_TYPE": "rebuild", "X": "1"}, active=False)],
        "homelab/b": [live(3, "old", "0 1 * * *")],
    })
    assert ss.main(["--file", str(file), "--apply", "--prune"], api=gl) == 0
    capsys.readouterr()
    assert ss.main(["--file", str(file)], api=gl) == 0
    assert "2 in sync" in capsys.readouterr().out


def test_variable_value_change_is_a_put(file: Path) -> None:
    gl = in_sync()
    gl.schedules["homelab/a"][0]["variables"] = [{"key": "SCHEDULE_TYPE", "value": "rebuild"}]
    ss.main(["--file", str(file), "--apply"], api=gl)
    assert ("PUT", "projects/homelab%2Fa/pipeline_schedules/1/variables/SCHEDULE_TYPE",
            {"value": "mirror"}) in gl.calls


def test_create_adds_variables(file: Path) -> None:
    gl = FakeGitLab({"homelab/b": [live(2, "nightly", "0 3 * * *")]})
    ss.main(["--file", str(file), "--apply"], api=gl)
    assert ("POST", "projects/homelab%2Fa/pipeline_schedules/101/variables",
            {"key": "SCHEDULE_TYPE", "value": "mirror"}) in gl.calls


def test_prune_deletes_unlisted(file: Path) -> None:
    gl = in_sync()
    gl.schedules["homelab/b"].append(live(3, "old", "0 1 * * *"))
    ss.main(["--file", str(file), "--apply", "--prune"], api=gl)
    assert ("DELETE", "projects/homelab%2Fb/pipeline_schedules/3", None) in gl.calls


def test_prune_needs_apply(file: Path) -> None:
    with pytest.raises(SystemExit):
        ss.main(["--file", str(file), "--prune"], api=in_sync())


def test_duplicate_schedule_rejected(tmp_path: Path) -> None:
    path = tmp_path / "s.yaml"
    path.write_text("schedules:\n  - {project: p, description: d, cron: x}\n"
                    "  - {project: p, description: d, cron: y}\n")
    with pytest.raises(ValueError, match="duplicate"):
        ss.load_desired(path)


@pytest.mark.parametrize("count", [0, 99, 100, 101, 250])
def test_all_pages_are_read(count: int) -> None:
    gl = FakeGitLab({"homelab/a": [live(i, f"s{i}", "0 4 * * *") for i in range(count)]})
    assert [s["id"] for s in ss.load_live({"homelab/a"}, gl)] == list(range(count))


def test_glab_api_failure_carries_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ss.subprocess, "run",
                        lambda cmd, **_: subprocess.CompletedProcess(cmd, 1, "", "401 Unauthorized\n"))
    with pytest.raises(ss.ApiError, match="GET projects/x: 401 Unauthorized"):
        ss.glab_api("projects/x")


def test_glab_api_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def hang(cmd: list[str], **kwargs: Any) -> None:
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(ss.subprocess, "run", hang)
    with pytest.raises(ss.ApiError, match="no answer within 60 s"):
        ss.glab_api("projects/x")


def test_hidden_variables_are_an_error_not_a_difference(tmp_path: Path) -> None:
    file = tmp_path / "schedules.yaml"
    file.write_text(FILE)
    live = {"id": 1, "description": "GitHub Mirror", "cron": "0 4 * * *",
            "cron_timezone": "Europe/Berlin", "ref": "refs/heads/main", "active": True}
    with pytest.raises(ss.ApiError, match="Maintainer"):
        ss.main(["--file", str(file)], api=FakeGitLab({"homelab/a": [live]}))


def test_token_api_reads_and_refuses_to_write(monkeypatch: pytest.MonkeyPatch) -> None:
    import requests

    seen: list[tuple[str, dict[str, str]]] = []

    class Resp:
        status_code, text = 200, "[]"

        def json(self) -> list[Any]:
            return []

    def fake_get(url: str, headers: dict[str, str], timeout: int) -> Resp:
        seen.append((url, headers))
        return Resp()

    monkeypatch.setattr(requests, "get", fake_get)
    api = ss.token_api("t0ken")
    assert api("projects/x/pipeline_schedules") == []
    assert seen == [(f"https://{ss.HOST}/api/v4/projects/x/pipeline_schedules", {"PRIVATE-TOKEN": "t0ken"})]
    with pytest.raises(ss.ApiError, match="reading only"):
        api("projects/x/pipeline_schedules", "POST", {})


def test_token_api_reports_a_refused_token(monkeypatch: pytest.MonkeyPatch) -> None:
    import requests

    class Resp:
        status_code, text = 401, "expired"

    monkeypatch.setattr(requests, "get", lambda *a, **k: Resp())
    with pytest.raises(ss.ApiError, match="401"):
        ss.token_api("t0ken")("projects/x/pipeline_schedules")


def test_schedule_names_and_variables():
    schedules = ss.load_desired(Path(__file__).resolve().parents[1] / "schedules.yaml")
    assert schedules
    for s in schedules:
        assert re.fullmatch(r"[A-Z][A-Za-z]*( [a-z]+)+", s["description"]), s["description"]
        assert not s["variables"], f"{s['description']}: GitLab refuses variables on a new schedule"
