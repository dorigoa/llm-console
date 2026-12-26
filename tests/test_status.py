import json
import subprocess
from pathlib import Path

import pytest
import yaml


CONFIG = Path(__file__).resolve().parent.parent / "config.yaml"


def _status_awk() -> str:
    data = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    linux = next(tab for tab in data["tabs"] if tab["id"] == "linux")
    section = next(section for section in linux["sections"] if section["id"] == "llama-server")
    command = section["status"]
    # The status command is `ps -eo args= | awk '...'`. Feed the same awk
    # program synthetic ps output instead of requiring a remote engine.
    return command.split("awk '", 1)[1].rsplit("'", 1)[0]


def _status_for(arguments: str) -> dict:
    result = subprocess.run(
        ["awk", _status_awk()],
        input=arguments + "\n",
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.parametrize(("spec_arg", "mtp_choice"), [
    (" --spec-type draft-mtp", "off"),  # MTP enabled: no -no-mtp in a Run.
    ("", "on"),                       # MTP disabled: -no-mtp in a Run.
])
def test_llama_status_maps_physical_mtp_to_the_option_id(spec_arg, mtp_choice):
    status = _status_for(
        "/opt/llama.cpp/llama-server --alias mistral5 "
        "-m /models/NemoChonk-Nano-95B-A7B-Preview-UD-Q4_K_XL.gguf "
        f"-c 524288 --cache-type-k q8_0{spec_arg}"
    )

    assert status == {
        "variant": "mistral-q4",
        "options": {"context": "512k", "kv8": "on", "mtp": mtp_choice},
    }
