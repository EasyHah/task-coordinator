import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

scripts = Path(__file__).resolve().parents[1] / "scripts"
a, b, c, d = [str(uuid.uuid4()) for _ in range(4)]
with tempfile.TemporaryDirectory(prefix="coordinator-test-") as folder:

    def call(me, *argv, ok=True, script="relay"):
        env = dict(os.environ, CODEX_THREAD_ID=me, TASK_COORDINATOR_MEMORY_DIR=folder)
        env["TASK_COORDINATOR_PROFILE"] = str(Path(folder) / "profile.md")
        p = subprocess.run(
            [sys.executable, "-I", str(scripts / (script + ".py")), *map(str, argv)],
            env=env,
            check=False,
            capture_output=True,
        )
        assert p.stdout, p.stderr
        x = json.loads(p.stdout)
        assert (p.returncode == 0) == x["ok"] == ok, (argv, x)
        return x

    t = "rig-test"
    assert "send_message_to_thread" in call(a, "issue", t)["append_to_prompt"]
    call(a, "report", t, 1, "卡点", "无", ok=False)
    p = call(b, "report", t, 1, "卡点", "需要参考图")
    assert p["send"] and p["message"]["threadId"] == a
    assert "需要参考图" not in p["message"]["prompt"]
    call(a, "ack", t, 1, ok=False)
    call(a, "bind", t, d, ok=False)
    call(a, "bind", t, b)
    assert not call(b, "report", t, 1, "卡点", "需要参考图")["send"]
    call(b, "report", t, 1, "卡点", "修改", ok=False)
    call(d, "report", t, 2, "解除", "已解决", ok=False)
    assert len(call(a, "inbox")["events"]) == 1
    assert call(a, "start", script="daily")["reports"][0]["ticket"] == t
    call(c, "take", t, a)
    assert not call(a, "inbox")["events"]
    call(d, "take", t, a, ok=False)
    call(a, "ack", t, 1, ok=False)
    assert call(c, "inbox")["events"][0]["summary"] == "需要参考图"
    call(c, "ack", t, 1)
    call(c, "ack", t, 1)
    assert call(b, "report", t, 2, "解除", "找到图")["message"]["threadId"] == c
    call(b, "report", t, 4, "交付", "已验收", ok=False)
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda _: call(b, "report", t, 3, "交付", "可核实工程"), range(3)))
    assert sum(x["send"] for x in results) == 0
    assert sum(x.get("reason") == "batched" for x in results) == 1
    assert sum(bool(x.get("duplicate")) for x in results) == 2
    assert [r["seq"] for r in call(c, "inbox")["events"]] == [2, 3]
    call(c, "ack", t, 3)
    call(c, "ack", t, 2)
    assert call(c, "start", script="daily")["unhandled"] == 0

    def review(w, ticket, n, reviewer, verdict="通过", ok=True):
        return call(
            w,
            "report",
            ticket,
            n,
            "审阅",
            "清单 8/8，见批次表，未核图",
            "--reviewer",
            reviewer,
            "--version",
            "v2",
            "--verdict",
            verdict,
            ok=ok,
        )

    call(b, "report", t, 4, "审阅", "done", ok=False)
    review(b, t, 4, b, ok=False)
    review(b, t, 4, c, ok=False)
    passed = review(b, t, 4, "/root/reviewer_trial")
    assert "通过 · v2" not in passed["message"]["prompt"] and passed["message"]["threadId"] == c
    assert "通过 · v2" in call(c, "inbox", "--ticket", t, "--seq", 4)["events"][0]["summary"]
    assert not review(b, t, 4, "/root/reviewer_trial")["send"]
    call(c, "issue", t, "--review-only", ok=False)
    audit = "rig-review"
    prompt = call(c, "issue", audit, "--review-only")["append_to_prompt"]
    assert "spawn_agent" not in prompt and "reviewer.md" in prompt
    call(c, "bind", audit, d)
    review(d, audit, 1, b, ok=False)
    assert review(d, audit, 1, d, "返修")["reason"] == "batched"
    assert review(d, audit, 2, d, "缺证")["reason"] == "batched"
    assert review(d, audit, 3, d, "待裁决")["send"]
    assert [
        x["summary"].split(" · ")[0] for x in call(c, "inbox", "--ticket", audit)["events"]
    ] == ["【返修", "【缺证", "【待裁决"]
    assert call(a, "start", script="daily")["unhandled"] == 4
    assert call(b, "report", t, 5, "里程碑", "过程数据")["reason"] == "progress"
    assert call(c, "focus", "on")["focus"]
    assert call(c, "focus", "status")["focus"]
    assert not call(a, "focus", "status")["focus"]
    for n, kind in enumerate(["卡点", "解除", "交付", "失败", "里程碑"], 6):
        reply = call(b, "report", t, n, kind, "讨论期间的详细回报", "--attention")
        assert not reply["send"] and reply["reason"] == "focus"
    batch = call(c, "focus", "off")
    assert not batch["focus"] and batch["tickets"] == 2 and batch["pending"] == 10
    assert next(i for i in batch["items"] if i["ticket"] == t)["attention"] == 10
    assert "详细回报" not in str(batch) and call(c, "digest")["pending"] == 10
    assert len(call(c, "inbox", "--ticket", t, "--seq", 7)["events"]) == 1
    assert not call(a, "digest")["tickets"]
    assert not call(a, "inbox", "--ticket", t)["events"]
    print(
        "PASS focused discussion, quiet milestones, compact alerts, escalation, digest, scoped reads"
    )
    for i, phase in enumerate(["待审阅", "返修中", "待复审", "完成"], 1):
        args = [
            "record",
            "--project",
            "inbox",
            "--key",
            "review",
            "--source",
            "reviewer trial",
            "--revision",
            i,
            "--summary",
            "test",
            "--owner",
            "author",
            "--scope",
            "test",
            "--phase",
            phase,
        ]
        if i < 4:
            call(a, *args, script="memory", ok=False)
            args += ["--next", "检查变更"]
        call(a, *args, script="memory")
        state = call(a, "start", script="daily")
        assert [r["phase"] for r in state["tasks"]] == ([phase] if i < 4 else [])
    print("PASS review roles, required fields, verdicts, handoff states and closure")
    print(
        "PASS local route, early report, dedupe, misrouting, next-day takeover, missed delivery recovery, duplicate ack, concurrency"
    )
