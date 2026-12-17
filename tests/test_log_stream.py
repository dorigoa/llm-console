"""The live engine-log stream: /api/sections/{tab}/{section}/log-stream (SSE)."""

import httpx
import pytest

from app.main import CSRF_HEADER, _log_tail_command, create_app
from app.runner import DryRunRunner

from conftest import REPO_CONFIG

pytestmark = pytest.mark.anyio


def test_tilde_stays_expanded_by_the_remote_shell():
    # A ~ (or the $HOME it becomes) between single quotes would never expand:
    # ls would look for a file literally named "$HOME/...".
    cmd = _log_tail_command("~/ai-start-scripts/splash/run.log")
    assert "ls -t $HOME/ai-start-scripts/splash/run.log " in cmd
    assert "'$HOME" not in cmd


def test_glob_stays_unquoted_and_tilde_becomes_home():
    cmd = _log_tail_command("~/ai-start-scripts/llama/llama-server-*.log")
    assert "ls -t $HOME/ai-start-scripts/llama/llama-server-*.log " in cmd


def test_plain_path_is_quoted_when_it_has_shell_metacharacters():
    cmd = _log_tail_command("/var/log/my engine.log")
    assert "ls -t '/var/log/my engine.log' " in cmd


def test_turbofieldfare_follows_the_newest_turboff_log():
    # A new turboff-<timestamp>.log per Run: the glob makes tail follow the newest.
    cmd = _log_tail_command("~/ai-start-scripts/turboff/turboff-*.log")
    assert "ls -t $HOME/ai-start-scripts/turboff/turboff-*.log " in cmd


def test_strata_follows_the_newest_runtime_server_log():
    # One launch-<build>-<ctx>.server.log per launch; the newest is the active one.
    cmd = _log_tail_command("~/.local/state/strata/runtime/launch-*.server.log")
    assert "ls -t $HOME/.local/state/strata/runtime/launch-*.server.log " in cmd


async def test_config_marks_sections_with_a_log_file(client):
    cfg = (await client.get("/api/config")).json()
    sections = {s["id"]: s for s in cfg["tabs"][0]["sections"]}   # tab "linux"
    assert sections["llama-server"]["has_log"] is True
    assert sections["strata"]["has_log"] is True


async def test_no_log_file_is_a_client_error(tmp_path):
    # Every section of the repo config has a log file: use a minimal one without.
    cfg = tmp_path / "config.yaml"
    cfg.write_text("""
hosts: { box: { address: 10.0.0.1, user: u } }
tabs:
  - id: t
    label: T
    host: box
    sections:
      - id: s
        label: S
        variants: { v: "true" }
        stop: "true"
""", encoding="utf-8")
    app = create_app(cfg, runner=DryRunRunner())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test",
                                 headers={CSRF_HEADER: "1"}) as c:
        resp = await c.get("/api/sections/t/s/log-stream")
    assert resp.status_code == 400


async def test_dry_run_reports_the_command_without_connecting():
    app = create_app(REPO_CONFIG, runner=DryRunRunner())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test",
                                 headers={CSRF_HEADER: "1"}) as c:
        resp = await c.get("/api/sections/linux/llama-server/log-stream")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert "llama-server-*.log" in resp.text
    assert "dry-run" in resp.text