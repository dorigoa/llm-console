import asyncio

import httpx
import pytest
import yaml

from app.config import Config
from app.jobs import JobManager, JobState
from app.main import CSRF_HEADER, create_app

pytestmark = pytest.mark.anyio


class StatusRunner:
    def __init__(self, result=(1, []), gate=None):
        self.result = result
        self.gate = gate
        self.calls = []

    async def probe(self, argv, timeout):
        self.calls.append(argv[-1])
        if self.gate is not None:
            await self.gate.wait()
        return self.result

    async def run(self, argv, timeout, on_output):
        raise AssertionError("startup recovery must not run a job")


def make_config(section):
    return Config.model_validate({
        "ssh": {"remote_path_prefix": None},
        "hosts": {"pc": {"address": "10.0.0.1", "user": "u"}},
        "tabs": [{"id": "linux", "label": "Linux", "host": "pc", "sections": [section]}],
    })


def multi_variant_section(**overrides):
    section = {
        "id": "engine",
        "label": "Engine",
        "variants": {
            "q4": {"command": "run-q4 --context {context}", "model": "Q4"},
            "q8": {"command": "run-q8 --context {context}", "model": "Q8"},
        },
        "options": {
            "context": {
                "legend": "Context",
                "default": "256k",
                "choices": {"64k": 65536, "256k": 262144},
            }
        },
        "running": "is-on",
        "status": "status-command",
    }
    section.update(overrides)
    return section


async def test_recovers_the_exact_variant_and_options():
    runner = StatusRunner((0, ['{"variant":"q4","options":{"context":"64k"}}']))
    manager = JobManager(make_config(multi_variant_section()), runner)

    await manager.recover_running()

    job = manager.last("linux", "engine")
    assert job is not None
    assert job.state is JobState.SUCCEEDED
    assert job.action == "run"
    assert job.variant == "q4"
    assert job.options == {"context": "64k"}
    assert job.exit_code == 0
    assert runner.calls == ["status-command"]


async def test_single_variant_can_use_the_existing_running_check():
    section = {
        "id": "engine", "label": "Engine", "variants": {"only": "run"},
        "running": "is-on",
    }
    runner = StatusRunner((0, []))
    manager = JobManager(make_config(section), runner)

    await manager.recover_running()

    job = manager.last("linux", "engine")
    assert job is not None and job.variant == "only"
    assert job.options == {}
    assert runner.calls == ["is-on"]


async def test_ambiguous_sections_are_not_guessed():
    section = multi_variant_section(status=None)
    runner = StatusRunner((0, []))
    manager = JobManager(make_config(section), runner)

    await manager.recover_running()

    assert manager.last("linux", "engine") is None
    assert runner.calls == []


@pytest.mark.parametrize("payload", [
    '{"variant":"missing","options":{"context":"64k"}}',
    '{"variant":"q4","options":{}}',
    '{"variant":"q4","options":{"context":"unknown"}}',
    'not json',
])
async def test_invalid_status_does_not_create_a_label(payload):
    runner = StatusRunner((0, [payload]))
    manager = JobManager(make_config(multi_variant_section()), runner)

    await manager.recover_running()

    assert manager.last("linux", "engine") is None


async def test_off_and_failed_status_leave_the_label_empty():
    for result in ((1, []), (2, ["cannot tell"]), (None, [])):
        runner = StatusRunner(result)
        manager = JobManager(make_config(multi_variant_section()), runner)
        await manager.recover_running()
        assert manager.last("linux", "engine") is None


async def test_last_job_waits_for_startup_recovery(tmp_path):
    gate = asyncio.Event()
    runner = StatusRunner((0, ['{"variant":"q4","options":{"context":"64k"}}']), gate)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({
        "ssh": {"remote_path_prefix": None},
        "hosts": {"pc": {"address": "10.0.0.1", "user": "u"}},
        "tabs": [{"id": "linux", "label": "Linux", "host": "pc",
                  "sections": [multi_variant_section()]}],
    }), encoding="utf-8")
    app = create_app(path, runner=runner)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test",
                                     headers={CSRF_HEADER: "1"}) as client:
            # Run is refused while the initial scan is still in progress.
            response = await client.post("/api/sections/linux/engine/run",
                                         json={"variant": "q8"})
            assert response.status_code == 409
            gate.set()
            response = await client.get("/api/sections/linux/engine/job")
            assert response.status_code == 200
            job = response.json()["job"]
            assert job["variant"] == "q4"
            assert job["options"] == {"context": "64k"}
            assert job["state"] == "succeeded"


def test_status_command_gets_port_and_host_substitution():
    section = {
        "id": "engine", "label": "Engine", "port": 9000,
        "variants": {"only": "serve"},
        "status": "check {port} {host}",
    }
    config = make_config(section)
    loaded = config.tab("linux").section("engine")
    assert loaded.status == "check 9000 10.0.0.1"
