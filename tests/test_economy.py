"""Simulated conversations and counters. No live sessions, provider or network needed."""

import json
import os
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

scripts = Path(__file__).resolve().parents[1] / "scripts"
lead, worker, other, child = [str(uuid.uuid4()) for _ in range(4)]
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    mem = root / "memory"
    home = root / "codex"

    def call(*args, me=lead, script="relay", ok=True):
        env = dict(
            os.environ,
            TASK_COORDINATOR_MEMORY_DIR=str(mem),
            TASK_COORDINATOR_PROFILE=str(root / "prefs.md"),
            CODEX_HOME=str(home),
            CODEX_THREAD_ID=me,
        )
        r = subprocess.run(
            [sys.executable, "-I", str(scripts / (script + ".py")), *map(str, args)],
            env=env,
            capture_output=True,
            check=False,
        )
        obj = json.loads(r.stdout)
        assert obj["ok"] == ok == (r.returncode == 0), (args, obj, r.stderr)
        return obj

    assert call("policy", me="")["mode"] == "standard"
    policy_file = mem / "relay-policy.json"
    policy_file.write_text("[]", encoding="utf8")
    assert call("policy", ok=False)["error"]
    assert not call("digest")["economy"]
    policy_file.write_text('{"other":true}', encoding="utf8")
    assert call("policy", "economy", me="")["changed"]
    assert not call("policy", "economy")["changed"]
    assert json.loads(policy_file.read_text(encoding="utf8"))["other"]
    assert call("digest")["economy"]
    for ticket in ("a", "b", "c", "d", "e", "r"):
        opts = ["--review-only"] if ticket == "r" else []
        assert "--handoff" in call("issue", ticket, *opts)["append_to_prompt"]
        call("bind", ticket, worker)

    def report(t, n, k, *args):
        return call("report", t, n, k, "private report", *args, me=worker)

    def review(t, n, v):
        return report(
            t,
            n,
            "审阅",
            "--version",
            "v1",
            "--reviewer",
            worker if t == "r" else "judge",
            "--verdict",
            v,
        )

    assert not report("a", 1, "里程碑", "--attention")["send"]
    assert not review("a", 2, "返修")["send"]
    assert not review("a", 3, "通过")["send"]
    assert not report("a", 4, "解除")["send"]
    assert not report("a", 5, "交付")["send"]
    assert report("a", 6, "交付", "--handoff")["send"]
    assert report("a", 6, "交付", "--handoff")["duplicate"]
    assert report("a", 7, "交付", "--handoff")["reason"] == "batched"
    assert report("a", 8, "卡点")["send"]
    assert report("b", 1, "失败")["send"]
    assert review("c", 1, "待裁决")["send"]
    assert review("r", 1, "返修")["send"]
    call("focus", "on")
    assert report("d", 1, "失败")["reason"] == "focus"
    assert report("e", 1, "里程碑", "--handoff")["reason"] == "focus"
    assert call("focus", "off")["pending"] == 13
    call("ack-batch", "a:1", "a:99", ok=False)
    call("ack-batch", "a:1", me=other, ok=False)
    assert call("digest")["pending"] == 13
    assert call("ack-batch", "a:1", "a:2", "a:2", "e:1")["confirmed"] == 3
    assert call("digest")["pending"] == 10
    call("policy", "standard")
    assert not call("digest")["economy"]
    assert call("policy", "economy")["changed"]
    assert not call("policy")["changed"]
    for k, phase in [("current", "执行中"), ("later", "暂停")]:
        call(
            "record",
            "--project",
            "inbox",
            "--key",
            k,
            "--revision",
            1,
            "--owner",
            "owner",
            "--scope",
            "scope",
            "--source",
            "proof",
            "--next",
            "verify",
            "--phase",
            phase,
            "--summary",
            "long " * 500,
            script="memory",
        )
    short = call("brief", script="daily")
    assert short["count"] == 1 and len(short["items"][0]["summary"]) <= 90
    assert (
        call("brief", "--key", "later", "--project", "inbox", script="daily")["items"][0]["phase"]
        == "暂停"
    )
    assert not (mem / "daily").exists()
    zone = timezone(timedelta(hours=8))
    now = datetime.now(zone)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    folder = home / "sessions" / "2026" / "01" / "01"
    folder.mkdir(parents=True)
    for sid in (lead, child, other):
        src = {} if sid != child else {"subagent": {"thread_spawn": {"parent_thread_id": lead}}}
        rows = [{"payload": {"id": sid, "source": src}}]
        for stamp, count in [(start - timedelta(seconds=1), 1), (start, 2), (start, 2), (start, 3)]:
            val = {
                "input_tokens": 100 * count,
                "cached_input_tokens": 60 * count,
                "output_tokens": 10 * count,
            }
            rows.append(
                {
                    "type": "event_msg",
                    "timestamp": stamp.isoformat(),
                    "payload": {
                        "type": "token_count",
                        "info": {"total_token_usage": val, "last_token_usage": val},
                    },
                }
            )
        (folder / ("rollout-" + sid + ".jsonl")).write_text(
            "".join(json.dumps(row) + chr(10) for row in rows), encoding="utf8"
        )
    for kind in ("inventory", "analyze"):
        job = root / "bridge" / "jobs" / kind / "state.json"
        job.parent.mkdir(parents=True)
        job.write_text(
            json.dumps({"mode": kind, "created": now.isoformat(), "tokens": 421, "sessions": [{}]}),
            encoding="utf8",
        )
    report = call("--tokens", script="usage")
    s = report["relay_and_bridge"]
    assert (
        s["events"] == 13
        and s["wake_requests"] == 5
        and s["local_jobs"] == 1
        and s["harness_tokens"] == 421
    )
    stats = report["codex_thread_estimate"]
    assert [stats[k] for k in ("cached_input", "uncached_input", "output")] == [240, 160, 40], stats
    assert "codex_thread_estimate" not in call(script="usage")
    assert len(call("--tokens", "--ensure", script="usage")["updated"]) == 2
    assert not call("--tokens", "--ensure", script="usage")["updated"]
    for f in (root / "usage").glob("*.json"):
        data = f.read_text(encoding="utf8")
        assert not any(x in data for x in ["private report", worker, lead, child, str(root)])
    print(
        "PASS economy policy, action alerts, quiet feedback, batch rollback, stage brief, local usage and privacy"
    )
