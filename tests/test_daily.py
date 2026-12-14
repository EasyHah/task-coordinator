import concurrent.futures
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

skill = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(skill / "scripts"))
import daily

with tempfile.TemporaryDirectory(prefix="coordinator-test-") as tmp:
    base = Path(tmp) / "记忆 测试"
    os.environ["TASK_COORDINATOR_PROFILE"] = str(Path(tmp) / "profile.md")
    env = dict(os.environ, TASK_COORDINATOR_MEMORY_DIR=str(base))

    def cmd(*args, ok=True):
        p = subprocess.run(
            [sys.executable, "-I", str(skill / "scripts/memory.py"), *map(str, args)],
            env=env,
            check=False,
            capture_output=True,
        )
        r = json.loads(p.stdout)
        assert r["ok"] == ok == (p.returncode == 0), (r, p.stderr)
        return r

    def record(rev, phase, summary, extra=(), project="inbox", key="测试", ok=True):
        return cmd(
            "record",
            "--project",
            project,
            "--key",
            key,
            "--revision",
            rev,
            "--source",
            "test",
            "--summary",
            summary,
            "--scope",
            "同一工程",
            "--owner",
            "执行者",
            "--phase",
            phase,
            *extra,
            ok=ok,
        )

    def day(d):
        return daily.build(
            base, datetime.fromisoformat("2026-12-" + str(d) + "T20:00:00+08:00"), True
        )

    assert day(10)["days"] == 0
    record(1, "执行中", "核对", ok=False)
    a = (1, "待用户", "等待", ["--next", "选图"])
    assert record(*a)["result"] == "saved"
    assert record(*a)["result"] == "unchanged"
    record(1, "完成", "冲突", ok=False)
    record(2, "执行中", "核对", ["--next", "验收"])
    db = base / "inbox/memory.sqlite3"

    def timestamp(n, stamp):
        with sqlite3.connect(db) as c:
            c.execute("UPDATE history SET updated=? WHERE revision=?", (stamp, n))

    timestamp(1, "2026-12-10T15:59:59+00:00")
    timestamp(2, "2026-12-10T16:00:00+00:00")
    r = day(11)
    assert r["days"] == 2 and r["pending"] == 1 and r["tasks"][0]["next"] == "验收"
    f = base / "daily/2026-12-10.md"
    previous = f.read_bytes()
    assert "核对" not in previous.decode() and "选图" in previous.decode()
    assert day(11)["updated"] == []
    assert day(12)["updated"] == ["2026-12-11"]
    assert day(13)["pending"] == 1
    record(3, "完成", "已通过", ["--lesson", "复用样张"])
    timestamp(3, "2026-12-10T17:00:00+00:00")
    r = day(13)
    assert r["pending"] == 0 and r["lessons"][0]["lesson"] == "复用样张"
    assert "执行中" in (base / "daily/2026-12-11.md").read_text(encoding="utf8")
    assert f.read_bytes() == previous
    cmd("archive", "--project", "inbox", "--key", "测试", "--revision", 4, "--source", "test")
    assert not day(13)["lessons"]
    record(1, "待用户", "新工程", ["--next", "选择"], tmp)
    assert day(13)["pending"] == 1 and day(13)["projects"] == 2

    def race(i):
        if i % 2:
            return record(1, "完成", str(i), project=tmp, key=str(i))
        return day(13)

    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        assert all(r["ok"] for r in pool.map(race, range(16)))
    assert len(cmd("open", "--project", tmp)["active"]) == 9
    assert day(13)["pending"] == 1
    assert day(13)["updated"] == []
    print(
        "PASS midnight, replay, conflict, carryover, closure, lessons, invalidation, isolation, parallel writes and sync"
    )
