"""Check that replacing the checkout leaves personal preferences and memory alone."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

source = Path(__file__).resolve().parents[1]

with tempfile.TemporaryDirectory(prefix="coordinator-profile-") as tmp:
    root = Path(tmp)
    home = root / "local user"
    profile = home / ".task-coordinator" / "profile.md"
    base = home / ".task-coordinator" / "memory"
    env = dict(
        os.environ, HOME=str(home), USERPROFILE=str(home), TASK_COORDINATOR_MEMORY_DIR=str(base)
    )
    env.pop("TASK_COORDINATOR_PROFILE", None)

    def checkout(name):
        target = root / name
        for folder in ("scripts", "templates"):
            shutil.copytree(source / folder, target / folder)
        return target

    def run(script, *args, ok=True):
        p = subprocess.run(
            [sys.executable, "-I", str(skill / "scripts" / (script + ".py")), *args],
            check=False,
            env=env,
            capture_output=True,
        )
        data = json.loads(p.stdout)
        assert data["ok"] == ok == (p.returncode == 0), (p.stderr, data)
        return data

    skill = checkout("v1")
    assert run("daily", "start")["profile_path"] is None
    assert not profile.exists()
    assert run("daily", "init")["created"]
    assert profile.read_bytes() == (source / "templates/profile.example.md").read_bytes()
    private = "Example private preference 8a7284"
    profile.write_text(private, encoding="utf-8")
    assert not run("daily", "init")["created"]
    assert run(
        "memory",
        "record",
        "--project",
        "inbox",
        "--key",
        "job",
        "--revision",
        "1",
        "--scope",
        "fixture",
        "--source",
        "sample",
        "--summary",
        "check version",
        "--owner",
        "test",
        "--phase",
        "待复审",
        "--next",
        "read report",
    )["ok"]
    skill = checkout("v2")
    receipt = run("daily", "start")
    assert Path(receipt["profile_path"]) == profile
    assert receipt["tasks"][0]["key"] == "job"
    assert private not in json.dumps(receipt)
    assert Path(run("memory", "open", "--project", "inbox")["profile_path"]) == profile
    assert "profile_path" not in run("daily", "sync")
    assert all(private.encode() not in p.read_bytes() for p in base.rglob("*") if p.is_file())
    env["TASK_COORDINATOR_PROFILE"] = str(root / "其他位置" / "偏好.md")
    assert run("daily", "init")["created"]
    assert run("daily", "start")["profile_path"] == env["TASK_COORDINATOR_PROFILE"]
    for bad in ("relative.md", str(skill / "profile.md")):
        env["TASK_COORDINATOR_PROFILE"] = bad
        assert run("daily", "init", ok=False)["error"]
        assert run("daily", "start")["profile_error"]
        assert run("daily", "sync")["pending"] == 1
    assert profile.read_text(encoding="utf8") == private
    print("PASS optional profile, no overwrite, upgrade, path validation, archive isolation")
