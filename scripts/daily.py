"""Build daily handoffs from versioned project records. No chat or network access."""

import argparse
import json
import os
import runpy
import sqlite3
import sys
import tempfile
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

ZONE = timezone(timedelta(hours=8))
PENDING = (
    "待用户",
    "待核实",
    "派发中",
    "待复审",
    "待审阅",
    "待验收",
    "返修中",
    "执行中",
    "待派",
    "暂停",
)
memory = runpy.run_path(str(Path(__file__).with_name("memory.py")))
board = memory["board"]


def initialize_profile():
    """Install a fresh template without opening existing settings for writing."""
    dest = memory["profile_path"]()
    template = Path(__file__).resolve().parents[1] / "templates" / "profile.example.md"
    content = template.read_bytes()
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        fd = os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
    except FileExistsError:
        return {"ok": True, "profile_path": str(dest), "created": False}
    with os.fdopen(fd, "wb") as stream:
        stream.write(content)
    return {"ok": True, "profile_path": str(dest), "created": True}


def read_project(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=20)) as db:
        db.execute("BEGIN")
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_info'"
        ).fetchone():
            project = db.execute("SELECT path FROM project_info WHERE id=1").fetchone()[0]
        else:
            # Older databases store the display path only in the generated handoff.
            project = (
                (path.parent / "handoff.md").read_text(encoding="utf-8-sig").splitlines()[2].strip()
            )
        if not project:
            raise ValueError(f"missing project identity in {path}")
        for key, rev, data, updated in db.execute("SELECT key,revision,data,updated FROM history"):
            row = json.loads(data)
            stamp = datetime.fromisoformat(updated).astimezone(ZONE)
            phase = "已归档" if row["state"] == "archived" else row.get("phase", "旧记录待核对")
            yield dict(
                row,
                key=key,
                rev=rev,
                project=project,
                phase=phase,
                date=stamp.date().isoformat(),
                time=stamp.strftime("%H:%M:%S"),
                uid=(path.parent.name, key),
            )


def publish(path, lines):
    data = ("\n".join(lines).rstrip() + "\n").encode("utf-8")
    if path.exists() and path.read_bytes() == data:
        return False
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(data)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return True


def one(value):
    return " ".join(str(value or "").split())


def brief(base, key=None, project=None):
    """Read only the current stage of each active item. No archive rebuild."""
    items = []
    if project:
        project, folder = memory["project_directory"](project)
        files = [folder / "memory.sqlite3"]
    else:
        files = sorted(base.glob("*/memory.sqlite3"))

    def clip(value, limit):
        text = one(value)
        return text if len(text) <= limit else text[: limit - 1] + "…"

    for path in files:
        if not path.exists():
            continue
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=15)) as db:
            rows = memory["latest_records"](db)
            if not rows:
                continue
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='project_info'").fetchone():
                name = db.execute("SELECT path FROM project_info WHERE id=1").fetchone()[0]
            else:
                name = (
                    (path.parent / "handoff.md")
                    .read_text(encoding="utf-8-sig")
                    .splitlines()[2]
                    .strip()
                )
            for k, row in rows.items():
                phase = row.get("phase")
                if row["state"] != "active" or (key and key != k):
                    continue
                if not key and (phase not in PENDING or phase == "暂停"):
                    continue
                item = {
                    "project": name,
                    "key": k,
                    "revision": row["revision"],
                    "phase": phase,
                    "summary": clip(row.get("summary"), 90),
                    "owner": clip(row.get("owner"), 66),
                    "next": clip(row.get("next"), 76),
                    "source": clip(row.get("source"), 68),
                }
                items.append(item)
    items.sort(key=lambda r: PENDING.index(r["phase"]) if r["phase"] in PENDING else len(PENDING))
    return {"ok": True, "count": len(items), "items": items, **memory["discover_profile"]()}


def pending_reports(base):
    path = base / "relay.sqlite3"
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=15)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone():
            return []
        return [
            dict(row)
            for row in db.execute("""SELECT ticket,seq,kind,created,coordinator,worker,sender
                    FROM events JOIN routes USING(ticket) WHERE handled=0 ORDER BY created,seq""")
        ]


def entry(row, history=()):
    lines = [
        f"### {row['phase']} · {one(row['key'])} · r{row['rev']}",
        "",
        one(row.get("summary")) or "已归档。",
        "",
    ]
    if "writes" in row:
        lines.append("- 写入范围　" + ("、".join(row["writes"]) or "只读"))
    if row.get("ready"):
        lines.append("- 可派发，尚未投递")
    for field, label in (
        ("after", "前置任务"),
        ("blocked_by", "仍在等待"),
        ("conflicts", "写入冲突"),
    ):
        if row.get(field):
            lines.append(f"- {label}　" + "、".join(row[field]))
    for field, label in (
        ("next", "下一步"),
        ("lesson", "可复用经验"),
        ("scope", "范围"),
        ("owner", "负责人"),
        ("source", "依据"),
        ("project", "项目"),
    ):
        if row.get(field):
            lines.append(f"- {label}　{one(row[field])}")
    lines.append(f"- 更新　{row['date']} {row['time']}（UTC+8）")
    if len(history) > 1:
        lines.extend(["", "当日较早记录", ""])
        for item in history[:-1]:
            lines.append(
                f"- {item['time']} · r{item['rev']} · {item['phase']}　"
                f"{one(item.get('summary'))}　{one(item.get('lesson'))}　{one(item['source'])}"
            )
    return lines + [""]


def write_todo(folder, today, waiting, reports):
    """Only confirmed human actions belong on the personal list."""
    grouped = {}
    counts = {"执行中": 0, "协调者跟进": 0, "暂停": 0}
    for row in waiting:
        phase = row["phase"]
        if phase == "待用户":
            action = one(row.get("next")) or one(row.get("summary")) or row["key"]
            grouped.setdefault((row["project"], action), []).append(row["key"])
        elif phase == "暂停":
            counts["暂停"] += 1
        elif phase in ("执行中", "返修中"):
            counts["执行中"] += 1
        else:
            counts["协调者跟进"] += 1
    decisions = [
        {"project": project, "action": action, "keys": keys}
        for (project, action), keys in grouped.items()
    ]
    lines = [f"# 我的待办 · {today}", ""]
    if decisions:
        for number, item in enumerate(decisions, 1):
            project = Path(item["project"]).name if item["project"] != "inbox" else "综合"
            lines.append(f"{number}. **{one(project)}**　{item['action']}")
    else:
        lines.append("目前没有已确认需要你处理的事项。")
    lines += [
        "",
        "## 后台工作",
        "",
        "　·　".join(f"{label} {number}" for label, number in counts.items()),
    ]
    if reports:
        tickets = len({r["ticket"] for r in reports})
        lines += ["", f"另有 {tickets} 个工单的回报待协调者核对。"]
    lines += ["", "[查看完整交接](index.md)"]
    path = folder / "todo.md"
    publish(path, lines)
    return {
        "todo": str(path),
        "decision_count": len(decisions),
        "decisions": decisions[:3],
        "background": counts,
    }


def build(base, now, brief, todo_only=False):
    today = now.astimezone(ZONE).date().isoformat()
    folder = base / "daily"
    folder.mkdir(parents=True, exist_ok=True)
    # Serialize publishers without locking out project writers.
    with closing(sqlite3.connect(folder / "sync.sqlite3", timeout=30)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        days = defaultdict(lambda: defaultdict(list))
        latest = {}
        paths = {}
        for path in sorted(base.glob("*/memory.sqlite3")):
            for row in read_project(path):
                uid = row["uid"]
                paths[uid[0]] = row["project"]
                days[row["date"]][uid].append(row)
                if uid not in latest or row["rev"] > latest[uid]["rev"]:
                    latest[uid] = row
        changed = []
        for day, groups in sorted(days.items()):
            lines = [
                f"# {day} 工作交接",
                "",
                "按新加坡时间汇总当天有变化的事项。旧记录未经重新验收。",
                "",
            ]
            if day == today:
                lines += ["**今日进行中**", ""]
            for uid, versions in sorted(groups.items()):
                versions.sort(key=lambda r: r["rev"])
                lines.extend(entry(versions[-1], versions))
            if publish(folder / (day + ".md"), lines):
                changed.append(day)
        projects = defaultdict(dict)
        for (ident, key), row in latest.items():
            projects[ident][key] = row
        for members in projects.values():
            for key, view in board(members).items():
                members[key].update(view)
        active = [r for r in latest.values() if r["phase"] != "已归档"]
        recent = sorted(active, key=lambda r: (r["date"], r["time"], r["rev"]), reverse=True)
        waiting = sorted(
            [r for r in recent if r["phase"] in PENDING], key=lambda r: PENDING.index(r["phase"])
        )
        lessons = [
            r
            for r in recent
            if r["phase"] in ("决定", "经验") or (r.get("lesson") and r["phase"] == "完成")
        ]
        finished = [r for r in recent if r["phase"] == "完成" and not r.get("lesson")]
        old = [r for r in recent if r["phase"] == "旧记录待核对"]
        reports = pending_reports(base)
        todo = write_todo(folder, today, waiting, reports)
        lines = [
            "# 每日协调交接",
            "",
            "[只看我的待办](todo.md)",
            "",
            "先核实当前负责人和原始证据。历史决定仅在原范围内适用。",
            "",
        ]
        if reports:
            lines += ["## 待核实的执行回报", ""]
            for r in reports:
                lines.append(f"- {r['ticket']} #{r['seq']} · {r['kind']} · {r['sender']}")
            lines.append("")
        lines += ["## 需要继续跟进", ""]
        if not waiting:
            lines += ["暂无已登记的未结任务。", ""]
        for row in waiting:
            lines.extend(entry(row))
        for label, collection in (("近期决定与经验", lessons[:10]), ("最近交付", finished[:5])):
            if collection:
                lines += ["## " + label, ""]
                for row in collection:
                    lines.extend(entry(row))
        lines += ["## 项目记忆", "", f"另有 {len(old)} 条旧版记录未标记状态，不自动派发。", ""]
        for ident, project in sorted(paths.items()):
            lines.append(f"- [{one(project)}](../{ident}/handoff.md)")
        lines += ["", "## 按日查阅", ""]
        for day in sorted(days, reverse=True):
            lines.append(
                f"- [{day}]({day}.md) · {len(days[day])} 项"
                + (" · 今日进行中" if day == today else "")
            )
        index = folder / "index.md"
        publish(index, lines)
        receipt = {
            "ok": True,
            "today": today,
            "index": str(index),
            "updated": changed,
            "days": len(days),
            "pending": len(waiting),
            "legacy": len(old),
            "projects": len(paths),
            "unhandled": len(reports),
        }
        if brief:
            receipt.update(memory["discover_profile"]())
            receipt.update(todo)
            if todo_only:
                return receipt

            def compact(row):
                return {
                    k: row[k]
                    for k in (
                        "project",
                        "key",
                        "rev",
                        "date",
                        "phase",
                        "owner",
                        "summary",
                        "next",
                        "lesson",
                        "source",
                        "ready",
                        "writes",
                        "after",
                        "blocked_by",
                        "conflicts",
                        "scope_known",
                    )
                    if k in row and row[k] is not None
                }

            receipt.update(
                reports=reports,
                tasks=[compact(r) for r in waiting],
                lessons=[compact(r) for r in lessons[:5]],
                finished=[compact(r) for r in finished[:5]],
                recent_days=sorted(days, reverse=True)[:3],
                project_paths=list(paths.values()),
            )
        return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "sync", "init", "todo", "brief"))
    parser.add_argument("--key")
    parser.add_argument("--project")
    args = parser.parse_args()
    if (args.key or args.project) and args.action != "brief":
        parser.error("--key and --project require brief")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.action == "init":
            print(json.dumps(initialize_profile(), ensure_ascii=False))
            sys.exit(0)
        root = Path(
            os.environ.get(
                "TASK_COORDINATOR_MEMORY_DIR", Path.home() / ".task-coordinator" / "memory"
            )
        )
        if not root.is_absolute():
            raise ValueError("use an absolute memory directory")
        if args.action == "brief":
            print(json.dumps(brief(root.resolve(), args.key, args.project), ensure_ascii=False))
            sys.exit(0)
        print(
            json.dumps(
                build(
                    root.resolve(), datetime.now(ZONE), args.action != "sync", args.action == "todo"
                ),
                ensure_ascii=False,
            )
        )
    except (
        OSError,
        ValueError,
        sqlite3.Error,
        KeyError,
        IndexError,
        TypeError,
        RuntimeError,
    ) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        sys.exit(1)
