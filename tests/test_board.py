import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

scripts = Path(__file__).resolve().parents[1] / "scripts"
with tempfile.TemporaryDirectory(prefix="coordinator-test-") as tmp:
    project = Path(tmp) / "项目 A"
    project.mkdir()
    env = dict(os.environ, TASK_COORDINATOR_MEMORY_DIR=str(Path(tmp) / "mem"))
    env["TASK_COORDINATOR_PROFILE"] = str(Path(tmp) / "profile.md")

    def call(*args, ok=True, script="memory"):
        tail = ["--project", str(project)] if script == "memory" else []
        r = subprocess.run(
            [sys.executable, "-I", str(scripts / (script + ".py")), *map(str, args), *tail],
            env=env,
            check=False,
            capture_output=True,
        )
        assert r.stdout, r.stderr
        x = json.loads(r.stdout)
        if ok != None:
            assert x["ok"] == ok == (r.returncode == 0), (args, x)
        return x

    def rec(k, n, *extra, phase="待派", ok=True):
        return call(
            "record",
            "--key",
            k,
            "--revision",
            n,
            "--source",
            "fixture",
            "--summary",
            k,
            "--scope",
            "test",
            "--owner",
            "角色",
            "--phase",
            phase,
            "--next",
            "按条件执行",
            *extra,
            ok=ok,
        )

    def claim(k, n, owner, ok=True):
        return call(
            "claim", "--key", k, "--revision", n, "--source", "fixture", "--owner", owner, ok=ok
        )

    def board():
        return {r["key"]: r for r in call("board")["tasks"]}

    rec("author", 1, "--writes", "Spine/hand", "--writes", "previews/hand.webp")
    rec("review", 1, "--after", "author", "--read-only")
    rec("same", 1, "--writes", r"spine\Hand\mesh.json")
    rec("other", 1, "--writes", "spine/hand2")
    rec("parent", 1, "--writes", "SPINE")
    rec("sample", 1, "--read-only")
    rec("legacy", 1)
    rec("bad", 1, "--writes", "Z:/outside", ok=False)
    rec("bad", 1, "--writes", "../shared", ok=False)
    rec("bad", 1, "--after", "nothing", ok=False)
    rec("author", 2, "--after", "review", ok=False)
    assert board()["review"]["blocked_by"] == ["author"]
    claim("review", 1, "lead", False)
    claim("legacy", 1, "lead", False)
    with ThreadPoolExecutor(2) as pool:
        rs = list(pool.map(lambda owner: claim("author", 1, owner, None), ["a", "b"]))
    assert sum(x.get("result") == "claimed" for x in rs) == 1, rs
    b = board()
    assert b["same"]["conflicts"] == b["parent"]["conflicts"] == ["author"]
    assert b["other"]["ready"] and b["sample"]["ready"]
    claim("same", 1, "lead", False)
    r = rec("author", 3, phase="执行中")
    assert "review" not in r["ready"]
    x = call("start", script="daily")
    assert any(t["key"] == "same" and t["conflicts"] == ["author"] for t in x["tasks"])
    assert "写入冲突" in Path(x["index"]).read_text(encoding="utf8")
    rec("author", 4, phase="待复审")
    assert not board()["review"]["ready"]
    r = rec("author", 5, phase="完成")
    assert {"review", "same", "parent"}.issubset(r["ready"])
    assert board()["review"]["writes"] == []
    claim("review", 1, "reviewer")
    with ThreadPoolExecutor(2) as pool:
        rs = list(pool.map(lambda k: claim(k, 1, "owner", None), ["same", "parent"]))
    assert sum(x.get("result") == "claimed" for x in rs) == 1, rs
    rec("downstream", 1, "--after", "author", "--after", "sample", "--read-only")
    rec("sample", 2, phase="取消")
    assert board()["downstream"]["blocked_by"] == ["sample"]
    rec("downstream", 2, "--no-after")
    assert board()["downstream"]["ready"]
    print(
        "PASS dependency, cycle, duplicate and overlapping claims, release after acceptance, cancellation, read-only, path normalization, isolated legacy records, daily board"
    )
