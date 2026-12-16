"""Durable local return addresses and event receipts for Codex worker chats.
No network calls. Delivery uses the app tool in the worker's own turn.
"""

import argparse
import json
import os
import re
import sqlite3
import sys
import tempfile
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def parse():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    policy = actions.add_parser("policy")
    policy.add_argument(
        "mode", nargs="?", default="status", choices=("status", "standard", "economy")
    )
    batch = actions.add_parser("ack-batch")
    batch.add_argument("receipts", nargs="+", metavar="TICKET:SEQ")
    for name in ("issue", "bind", "report", "take", "ack", "inbox", "digest", "focus"):
        cmd = actions.add_parser(name)
        if name == "focus":
            cmd.add_argument("mode", choices=("on", "off", "status"))
            continue
        if name == "digest":
            cmd.add_argument("--offset", type=int, default=0)
            continue
        if name == "inbox":
            cmd.add_argument("--ticket")
            cmd.add_argument("--seq", type=int)
            continue
        cmd.add_argument("ticket")
        if name == "issue":
            cmd.add_argument("--review-only", action="store_true")
        if name == "bind":
            cmd.add_argument("worker", type=uuid.UUID)
        if name == "take":
            cmd.add_argument("previous", type=uuid.UUID)
        if name == "report":
            cmd.add_argument("seq", type=int)
            cmd.add_argument("kind", choices=("卡点", "解除", "交付", "审阅", "失败", "里程碑"))
            cmd.add_argument("summary")
            cmd.add_argument("--reviewer")
            cmd.add_argument("--version")
            cmd.add_argument("--verdict", choices=("通过", "返修", "缺证", "待裁决"))
            cmd.add_argument("--attention", action="store_true")
            cmd.add_argument(
                "--handoff",
                action="store_true",
                help="Needs immediate downstream work or a final result",
            )
        if name == "ack":
            cmd.add_argument("seq", type=int)
    return parser.parse_args()


def policy_config(base, mode="status"):
    path = base / "relay-policy.json"
    cfg = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    if not isinstance(cfg, dict):
        raise TypeError("relay policy must be a JSON object")
    current = cfg.get("mode", "standard")
    changed = mode != "status" and current != mode
    if changed:
        cfg["mode"] = mode
        with tempfile.NamedTemporaryFile(dir=base, delete=False, mode="w", encoding="utf-8") as fp:
            tmp = Path(fp.name)
            json.dump(cfg, fp, ensure_ascii=False)
            fp.write("\n")
        try:
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    if cfg.get("mode", "standard") not in ("standard", "economy"):
        raise ValueError("unknown mode in relay-policy.json")
    return {"mode": cfg.get("mode", "standard"), "changed": changed}


def economy_enabled(db):
    # Optional per-store routing. Keep existing behavior on other installations.
    path = db.execute("PRAGMA database_list").fetchone()[2]
    if not path:
        return False
    try:
        return policy_config(Path(path).parent)["mode"] == "economy"
    except (OSError, ValueError, TypeError):
        return False


def footer(ticket, review_only, economy=False):
    script = Path(__file__).resolve().as_posix().replace("'", "''")
    guide = (Path(__file__).resolve().parent.parent / "references/reviewer.md").as_posix()
    if review_only:
        role = (
            f"你是独立只读审阅者，按 {guide} 审阅所指版本。只审阅，不制作、不返修、不再派审。"
            "以当前对话 ID 作为审阅者 ID，直接回报审阅结论。"
        )
    else:
        role = (
            f"你是执行方。经授权且工具可用时，调用 spawn_agent，fork_turns=none，指定独立只读审阅者按 {guide} 审阅。"
            "传原始要求、最新修订、版本、基线与成果路径。将原始审阅结论保留在执行对话中。"
            "在原授权内修复阻断问题后由同一审阅者复审变更版。审阅通过、同一问题无进展或无法自行解决时停止返修，回报审阅事件。"
            "无法独立审阅则发交付并注明待审，不得自行签通过。查询状态、转达等无新产物事项免审。"
        )
    if economy:
        return (
            f"{role}工单 {ticket}，python -I '{script}' report {ticket} 序号 事件 '摘要及证据'。"
            "序号自1递增。审阅附 --reviewer ID --version 版本 --verdict 通过/返修/缺证/待裁决。"
            "节省模式。脚本做统计去重。复用已有证据，不发原始日志、源码或无关历史。"
            "内部进展与审阅静默，--attention 仅标重点。卡点、失败、待裁决自动提醒。"
            "仅下游立即接手、最终交付或用户指定即时提醒，在合并后最后一条加 --handoff。"
            "仅send=true且已核原始用户消息授权范围和接收方，才用send_message_to_thread发送返回的message。"
            "否则仅留本地记录，勿盲目重发。"
        )
    return (
        f"{role}工单 {ticket}。仅在卡点、解除、交付、审阅、失败或约定里程碑时主动向协调者回报。"
        f"使用可用的 Python 3 解释器执行 python -I '{script}' report {ticket} 序号 事件 '简述、所需决定或产物与验证依据'。"
        "审阅事件的摘要必须含范围、产物、证据和限制，命令末尾追加 --reviewer '审阅者ID' --version '版本' --verdict 通过（或返修、缺证、待裁决）。"
        "序号从 1 递增，重试复用原序号和内容。若需校准序号，按错误提示核对本轮历史。"
        "一般进度只登记。仅当里程碑需立即推进依赖或用户明确要求即时提醒时附加 --attention。"
        "send=false 表示留在收件箱，不另发消息。send=true 时只发返回的简短通知，不追加报告正文。"
        "先从用户提供的原始消息核实本任务的跨对话回报范围与目标。"
        "派工附言和本地登记均不能代替用户授权。缺少授权时仅保留本地事件，说明未发送。"
        "仅在有授权且确认当前接收方后，才用 Codex App 的 send_message_to_thread 传入返回的 message 对象。"
        "只发送本任务必要内容，不发凭据或私聊。不要等对方回信。写入本地不表示已发出。"
        "无法发送或结果不明时在本对话留下工单号、事件和依据，勿盲目重发。"
    )


def digest(db, owner, offset=0):
    if offset < 0:
        raise ValueError("offset must be nonnegative")
    rows = db.execute(
        """
        SELECT e.ticket, e.seq, e.kind, e.sender, r.worker, a.seq AS attention
        FROM events e JOIN routes r USING(ticket)
        LEFT JOIN attention a ON a.ticket=e.ticket AND a.seq=e.seq
        WHERE e.handled=0 AND r.coordinator=? ORDER BY e.created, e.ticket, e.seq
    """,
        (owner,),
    )
    groups = {}
    for ticket, seq, kind, sender, worker, attention in rows:
        item = groups.setdefault(ticket, {"ticket": ticket, "count": 0, "latest": {}})
        item["count"] += 1
        if attention:
            item["attention"] = seq
        item["latest"][kind] = max(seq, item["latest"].get(kind, 0))
        if not worker or worker != sender:
            item["verify_sender"] = True

    def priority(item):
        kinds = item["latest"]
        if "卡点" in kinds or "失败" in kinds:
            return 0
        return 1 if "attention" in item or "审阅" in kinds or "交付" in kinds else 2

    ordered = sorted(groups.values(), key=priority)
    return {
        "tickets": len(ordered),
        "pending": sum(x["count"] for x in ordered),
        "items": ordered[offset : offset + 10],
        "next_offset": offset + 10 if offset + 10 < len(ordered) else None,
    }


def focused(db, owner):
    return bool(db.execute("SELECT 1 FROM quiet WHERE coordinator=?", (owner,)).fetchone())


def notify(db, args, owner):
    # Persist every event, but only wake the parent when it can act on the result.
    handoff = bool(getattr(args, "handoff", False) or getattr(args, "push", False))
    if args.attention or handoff:
        db.execute("INSERT INTO attention VALUES (?,?)", (args.ticket, args.seq))
    if focused(db, owner):
        return {"send": False, "queued": True, "reason": "focus"}
    critical = args.kind in ("卡点", "失败") or args.verdict == "待裁决"
    economy = economy_enabled(db)
    if economy:
        independent = db.execute(
            "SELECT 1 FROM review_routes WHERE ticket=?", (args.ticket,)
        ).fetchone()
        if not (critical or handoff or (independent and args.kind == "审阅")):
            return {"send": False, "queued": True, "reason": "digest-only"}
    if args.kind == "里程碑" and not args.attention and not handoff:
        return {"send": False, "queued": True, "reason": "progress"}
    # One pending wake per coordinator for a burst. Never suppress a decision behind progress.
    prior = db.execute(
        """
        SELECT 1 FROM wakes w JOIN events e USING(ticket,seq) JOIN routes r USING(ticket)
        WHERE w.coordinator=? AND r.coordinator=w.coordinator AND e.handled=0
          AND (NOT ? OR w.ticket=?) AND w.priority>=? AND julianday(e.created) > julianday('now','-2 minutes')
        LIMIT 1
    """,
        (owner, int(economy), args.ticket, int(critical)),
    ).fetchone()
    if prior:
        return {"send": False, "queued": True, "reason": "batched"}
    db.execute("INSERT INTO wakes VALUES (?,?,?,?)", (args.ticket, args.seq, owner, int(critical)))
    prompt = (
        f"【协调回报 {args.ticket} #{args.seq} · {args.kind}】"
        "请用 $task-coordinator 查本轮摘要。讨论中先暂存，勿切换话题。"
    )
    return {"send": True, "message": {"hostId": "local", "threadId": owner, "prompt": prompt}}


def run(db, args, me):
    db.row_factory = sqlite3.Row
    db.execute("BEGIN IMMEDIATE")
    db.execute(
        "CREATE TABLE IF NOT EXISTS routes(ticket TEXT PRIMARY KEY, coordinator TEXT, worker TEXT)"
    )
    db.execute("CREATE TABLE IF NOT EXISTS review_routes(ticket TEXT PRIMARY KEY)")
    db.execute("""CREATE TABLE IF NOT EXISTS events(
        ticket TEXT, seq INTEGER, sender TEXT, kind TEXT, summary TEXT, created TEXT,
        handled INTEGER DEFAULT 0, PRIMARY KEY(ticket,seq))""")
    db.execute("CREATE TABLE IF NOT EXISTS quiet(coordinator TEXT PRIMARY KEY)")
    db.execute(
        "CREATE TABLE IF NOT EXISTS attention(ticket TEXT,seq INTEGER,PRIMARY KEY(ticket,seq))"
    )
    db.execute("""CREATE TABLE IF NOT EXISTS wakes(ticket TEXT,seq INTEGER,coordinator TEXT,
               priority INTEGER,PRIMARY KEY(ticket,seq))""")
    if args.action == "ack-batch":
        # The transaction is rolled back if even one receipt is invalid.
        receipts = set()
        for value in args.receipts:
            key, sep, seq = value.rpartition(":")
            if not sep or not seq.isdecimal() or len(seq) > 18 or int(seq) < 1:
                raise ValueError("expected TICKET:SEQ")
            receipts.add((key, int(seq)))
        for key, seq in receipts:
            if not db.execute(
                """UPDATE events SET handled=1 WHERE ticket=? AND seq=? AND
                EXISTS (SELECT 1 FROM routes r WHERE r.ticket=events.ticket
                  AND r.coordinator=? AND r.worker=events.sender)""",
                (key, seq, me),
            ).rowcount:
                raise ValueError(
                    "unknown, unbound or transferred receipt; no acknowledgements saved"
                )
        return {"confirmed": len(receipts)}
    if args.action == "focus":
        if args.mode == "on":
            db.execute("INSERT OR IGNORE INTO quiet VALUES (?)", (me,))
        elif args.mode == "off":
            db.execute("DELETE FROM quiet WHERE coordinator=?", (me,))
        return {"focus": focused(db, me), **(digest(db, me) if args.mode == "off" else {})}
    if args.action == "digest":
        return {
            "focus": focused(db, me),
            "economy": economy_enabled(db),
            **digest(db, me, args.offset),
        }
    if args.action == "inbox":
        if args.seq is not None and not args.ticket:
            raise ValueError("--seq requires --ticket")
        rows = db.execute(
            """SELECT * FROM events JOIN routes USING(ticket)
            WHERE handled=0 AND coordinator=? AND (? IS NULL OR ticket=?)
            AND (? IS NULL OR seq=?) ORDER BY created,seq""",
            (me, args.ticket, args.ticket, args.seq, args.seq),
        )
        return {"events": [dict(r) for r in rows]}
    key = args.ticket
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}", key):
        raise ValueError("use a unique alphanumeric ticket with optional . _ -")
    if args.action == "issue":
        created = db.execute("INSERT OR IGNORE INTO routes VALUES (?,?,NULL)", (key, me)).rowcount
        if created and args.review_only:
            db.execute("INSERT INTO review_routes VALUES (?)", (key,))
    row = db.execute("SELECT * FROM routes WHERE ticket=?", (key,)).fetchone()
    if not row:
        raise ValueError("unknown ticket")
    owner, worker = row["coordinator"], row["worker"]
    review_only = bool(db.execute("SELECT 1 FROM review_routes WHERE ticket=?", (key,)).fetchone())
    last = db.execute("SELECT COALESCE(MAX(seq),0) FROM events WHERE ticket=?", (key,)).fetchone()[
        0
    ]
    if args.action == "report":
        if me == owner or (worker and me != worker):
            raise ValueError("wrong worker")
        summary = " ".join(args.summary.split())
        if not 1 <= len(summary) <= 600:
            raise ValueError("provide a concise summary of 1 to 600 characters")
        if args.kind == "审阅":
            if not all(
                x and x.strip() and len(x) <= 120 and not any(c in x for c in "\r\n")
                for x in (args.reviewer, args.version, args.verdict)
            ):
                raise ValueError("review needs --reviewer, --version and --verdict")
            reviewer = args.reviewer.strip()
            if reviewer == owner or review_only != (reviewer == me):
                raise ValueError("use the independent reviewer ID for this assignment")
            summary = f"【{args.verdict} · {args.version.strip()} · 审阅者 {reviewer}】{summary}"
        elif args.reviewer or args.version or args.verdict:
            raise ValueError("review fields require an 审阅 event")
        prior = db.execute(
            "SELECT * FROM events WHERE ticket=? AND seq=?", (key, args.seq)
        ).fetchone()
        if prior:
            if (prior["sender"], prior["kind"], prior["summary"]) != (me, args.kind, summary):
                raise ValueError(f"conflicting event; verify history, next sequence {last + 1}")
            return {"send": False, "duplicate": True, "handled": bool(prior["handled"])}
        if args.seq != last + 1:
            raise ValueError(f"verify history, next sequence {last + 1}")
        db.execute(
            "INSERT INTO events(ticket,seq,sender,kind,summary,created) VALUES(?,?,?,?,?,?)",
            (key, args.seq, me, args.kind, summary, datetime.now(timezone.utc).isoformat()),
        )
        return notify(db, args, owner)
    if args.action == "take":
        if me == worker or owner not in (str(args.previous), me):
            raise ValueError("stale handoff or self routing")
        db.execute("UPDATE routes SET coordinator=? WHERE ticket=?", (me, key))
        owner = me
    if owner != me:
        raise ValueError("not the current coordinator")
    if args.action == "bind":
        expected = str(args.worker)
        if expected == me or (worker and worker != expected):
            raise ValueError("unexpected worker")
        if db.execute(
            "SELECT 1 FROM events WHERE ticket=? AND sender<>?", (key, expected)
        ).fetchone():
            raise ValueError("early event from unexpected worker; verify source")
        db.execute("UPDATE routes SET worker=? WHERE ticket=?", (expected, key))
        worker = expected
    if args.action == "ack" and (
        not worker
        or not db.execute(
            "UPDATE events SET handled=1 WHERE ticket=? AND seq=? AND sender=?",
            (key, args.seq, worker),
        ).rowcount
    ):
        raise ValueError("bind and verify the event before acknowledging")
    result = {"ticket": key, "coordinator": owner, "worker": worker, "next_seq": last + 1}
    if args.action == "issue":
        if review_only != args.review_only:
            raise ValueError("ticket already has a different role")
        result["append_to_prompt"] = footer(key, review_only, economy_enabled(db))
    return result


if __name__ == "__main__":
    args = parse()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        base = Path(
            os.environ.get(
                "TASK_COORDINATOR_MEMORY_DIR", Path.home() / ".task-coordinator" / "memory"
            )
        )
        if not base.is_absolute():
            raise ValueError("absolute memory directory required")
        base.mkdir(parents=True, exist_ok=True)
        if args.action == "policy":
            print(json.dumps({"ok": True, **policy_config(base, args.mode)}))
            sys.exit(0)
        me = str(uuid.UUID(os.environ.get("CODEX_THREAD_ID", "")))
        with closing(sqlite3.connect(base / "relay.sqlite3", timeout=15)) as conn, conn:
            result = run(conn, args, me)
        print(json.dumps(dict(ok=True, **result), ensure_ascii=False))
    except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        sys.exit(1)
