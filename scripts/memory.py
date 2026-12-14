"""Project-scoped handoff memory for local chat coordinators (standard library)."""

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

PENDING = (
    "待派",
    "派发中",
    "待核实",
    "执行中",
    "待用户",
    "待验收",
    "暂停",
    "待审阅",
    "返修中",
    "待复审",
)
PHASES = PENDING + ("完成", "取消", "决定", "经验")


def profile_path():
    """Resolve a user-owned file independent of the skill checkout and task databases."""
    file = Path(
        os.environ.get("TASK_COORDINATOR_PROFILE", Path.home() / ".task-coordinator" / "profile.md")
    )
    if not file.is_absolute():
        raise ValueError("TASK_COORDINATOR_PROFILE requires an absolute file path")
    file = file.resolve()
    if file.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("keep the personal profile outside the skill checkout")
    if file.exists() and not file.is_file():
        raise ValueError("the personal profile must be a file")
    return file


def discover_profile():
    """Never block access to working memory when optional preferences are unavailable."""
    try:
        file = profile_path()
        return {"profile_path": str(file) if file.is_file() else None}
    except (OSError, ValueError, RuntimeError) as exc:
        return {"profile_path": None, "profile_error": str(exc)}


def nonempty(value):
    value = value.strip()
    if not value:
        raise argparse.ArgumentTypeError("value is empty")
    return value


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("open", "board", "claim", "record", "archive"):
        sub = actions.add_parser(action)
        sub.add_argument("--project", required=True, type=nonempty)
        if action in ("open", "board"):
            continue
        sub.add_argument("--key", required=True, type=nonempty)
        sub.add_argument("--revision", required=True, type=int)
        sub.add_argument("--source", required=True, type=nonempty)
        if action == "claim":
            sub.add_argument("--owner", required=True, type=nonempty)
            continue
        sub.add_argument("--summary", required=action == "record", type=nonempty)
        if action == "record":
            sub.add_argument("--scope", required=True, type=nonempty)
            sub.add_argument("--owner", required=True, type=nonempty)
            sub.add_argument("--phase", choices=PHASES)
            sub.add_argument("--next", type=nonempty)
            sub.add_argument("--lesson", type=nonempty)
            deps = sub.add_mutually_exclusive_group()
            deps.add_argument("--after", action="append", type=nonempty)
            deps.add_argument("--no-after", action="store_true")
            paths = sub.add_mutually_exclusive_group()
            paths.add_argument("--writes", action="append", type=nonempty)
            paths.add_argument("--read-only", action="store_true")
    return parser.parse_args()


def project_directory(project):
    base = Path(
        os.environ.get("TASK_COORDINATOR_MEMORY_DIR", Path.home() / ".task-coordinator" / "memory")
    )
    if not base.is_absolute():
        raise ValueError("TASK_COORDINATOR_MEMORY_DIR requires an absolute path")
    if project == "inbox":
        return project, base / "inbox"
    path = Path(project)
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("--project requires an existing absolute directory or inbox")
    resolved = str(path.resolve(strict=True))
    digest = hashlib.sha256(os.path.normcase(resolved).encode()).hexdigest()
    return resolved, base / digest


def latest_records(db):
    return {
        key: dict(json.loads(data), key=key, revision=rev)
        for key, rev, data in db.execute(
            "SELECT key, revision, data FROM history JOIN "
            "(SELECT key, MAX(revision) revision FROM history GROUP BY key) USING(key,revision)"
        )
    }


def relative_scope(value):
    p = PureWindowsPath(value)
    if p.anchor or ".." in p.parts or any(c in value for c in "*?:<>|"):
        raise ValueError(
            "write scopes must be project-relative files or directories without wildcards"
        )
    return p.as_posix()


def board(latest):
    tasks = {
        k: r for k, r in latest.items() if r["state"] == "active" and r.get("phase") in PENDING
    }
    occupied = {
        k: [PureWindowsPath(p) for p in r["writes"]]
        for k, r in tasks.items()
        if r.get("writes") and r["phase"] != "待派"
    }
    result = {}
    for key, row in tasks.items():
        deps = row.get("after", [])
        blocked = [
            k
            for k in deps
            if latest.get(k, {}).get("phase") != "完成" or latest[k]["state"] != "active"
        ]
        conflicts = set()
        for p in map(PureWindowsPath, row.get("writes", [])):
            for other, paths in occupied.items():
                if other != key and any(p == q or p in q.parents or q in p.parents for q in paths):
                    conflicts.add(other)
        ready = row["phase"] == "待派" and "writes" in row and not blocked and not conflicts
        result[key] = {
            "ready": ready,
            "blocked_by": blocked,
            "conflicts": sorted(conflicts),
            "scope_known": "writes" in row,
        }
    return result


def claim(db, args):
    latest = latest_records(db)
    row = latest.get(args.key)
    if not row or row["revision"] != args.revision:
        raise ValueError("stale claim; read the board again")
    view = board(latest).get(args.key)
    if not view or not view["ready"]:
        raise ValueError(f"task is not dispatchable: {view}")
    payload = {k: v for k, v in row.items() if k not in ("key", "revision")}
    payload.update(
        phase="派发中",
        owner=args.owner,
        source=args.source,
        next="核对本次投递回执，登记执行者。回执不明时先查重。",
    )
    db.execute(
        "INSERT INTO history VALUES (?, ?, ?, ?)",
        (
            args.key,
            args.revision + 1,
            json.dumps(payload, ensure_ascii=False),
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
    )
    return "claimed"


def update(db, args):
    if args.action == "claim":
        return claim(db, args)
    payload = {
        field: getattr(args, field, None) for field in ("summary", "scope", "owner", "source")
    }
    payload["state"] = "active" if args.action == "record" else "archived"
    for field in ("phase", "next", "lesson"):
        if getattr(args, field, None):
            payload[field] = getattr(args, field)
    if payload.get("phase") in PENDING and not payload.get("next"):
        raise ValueError("unfinished work needs --next")
    if args.action == "record":
        old = db.execute(
            "SELECT data FROM history WHERE key=? AND revision=?", (args.key, args.revision - 1)
        ).fetchone()
        old = json.loads(old[0]) if old else {}
        if args.after or args.no_after:
            payload["after"] = list(dict.fromkeys(args.after or []))
        elif "after" in old:
            payload["after"] = old["after"]
        if args.writes or args.read_only:
            if args.writes and args.project == "inbox":
                raise ValueError("write scopes need a real project directory")
            payload["writes"] = list(dict.fromkeys(map(relative_scope, args.writes or [])))
        elif "writes" in old:
            payload["writes"] = old["writes"]
    data = json.dumps(payload, ensure_ascii=False)
    prior = db.execute(
        "SELECT data FROM history WHERE key=? AND revision=?", (args.key, args.revision)
    ).fetchone()
    if prior:
        if prior[0] != data:
            raise ValueError("revision conflict; open memory and reconcile the source decision")
        return "unchanged"
    previous = db.execute("SELECT MAX(revision) FROM history WHERE key=?", (args.key,)).fetchone()[
        0
    ]
    expected = (previous or 0) + 1
    if expected != args.revision:
        raise ValueError(f"expected revision {expected}; open memory and reconcile before retrying")
    if args.action == "archive" and not previous:
        raise ValueError("cannot archive an unknown key")
    if payload.get("after"):
        latest = latest_records(db)
        todo, seen = list(payload["after"]), set()
        while todo:
            dep = todo.pop()
            if dep == args.key:
                raise ValueError("dependency cycle")
            if dep not in latest:
                raise ValueError(f"unknown upstream task: {dep}")
            if dep not in seen:
                seen.add(dep)
                todo.extend(latest[dep].get("after", []))
    db.execute(
        "INSERT INTO history VALUES (?, ?, ?, ?)",
        (args.key, args.revision, data, datetime.now(timezone.utc).isoformat(timespec="seconds")),
    )
    return "saved"


def render(path, project, active, history):
    lines = ["# 项目交接记忆", "", project, "", "## 活跃事项", ""]

    def append_item(item):
        lines.append(f"### {item['key']} · r{item['revision']}")
        lines.append("")
        if item.get("after"):
            lines.append("- 前置任务　" + "、".join(item["after"]))
        if "writes" in item:
            lines.append("- 写入范围　" + ("、".join(item["writes"]) or "只读"))
        for field, label in (
            ("phase", "状态"),
            ("summary", "结论"),
            ("next", "下一步"),
            ("lesson", "复用经验"),
            ("scope", "适用范围"),
            ("owner", "负责人"),
            ("source", "来源"),
            ("updated", "记录时间"),
        ):
            if item.get(field):
                lines.append(f"- {label}：{item[field]}")
        lines.append("")

    for item in active:
        append_item(item)
    if not active:
        lines.extend(["暂无活跃事项。", ""])
    if history:
        lines.extend(["## 历史版本与归档", ""])
        for item in history:
            if item["state"] == "archived":
                lines.extend(["**已归档**", ""])
            append_item(item)
    contents = "\n".join(lines).encode("utf-8")
    if path.exists() and path.read_bytes() == contents:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_bytes(contents)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def run(args):
    project, folder = project_directory(args.project)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "handoff.md"
    with closing(sqlite3.connect(folder / "memory.sqlite3", timeout=30)) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS history (key TEXT, revision INTEGER, data TEXT, updated TEXT,"
            " PRIMARY KEY(key, revision))"
        )
        result = "opened"
        if args.action not in ("open", "board"):
            with db:
                db.execute("BEGIN IMMEDIATE")
                result = update(db, args)
                db.execute(
                    "CREATE TABLE IF NOT EXISTS project_info (id INTEGER PRIMARY KEY, path TEXT)"
                )
                db.execute("INSERT OR REPLACE INTO project_info VALUES (1, ?)", (project,))
        if args.action == "board":
            latest = latest_records(db)
            tasks = [
                dict(
                    view,
                    key=k,
                    revision=latest[k]["revision"],
                    phase=latest[k]["phase"],
                    owner=latest[k]["owner"],
                    writes=latest[k].get("writes"),
                    after=latest[k].get("after", []),
                    next=latest[k].get("next"),
                )
                for k, view in board(latest).items()
            ]
            return {"ok": True, "project": project, "tasks": tasks}
        # Publish a fresh snapshot under the same writer lock, even after a retried commit.
        with db:
            db.execute("BEGIN IMMEDIATE")
            rows = [
                dict(json.loads(data), key=key, revision=rev, updated=stamp)
                for key, rev, data, stamp in db.execute(
                    "SELECT * FROM history ORDER BY key, revision DESC"
                )
            ]
            latest = {}
            for row in rows:
                latest.setdefault(row["key"], row)
            active = [row for row in latest.values() if row["state"] == "active"]
            history = [
                row for row in rows if row["state"] == "archived" or row is not latest[row["key"]]
            ]
            render(path, project, active, history)
    receipt = {"ok": True, "result": result, "project": project, "path": str(path.resolve())}
    if args.action == "open":
        receipt.update(
            active=active, revisions={key: row["revision"] for key, row in latest.items()}
        )
        receipt.update(discover_profile())
    else:
        revision = args.revision + int(args.action == "claim")
        receipt.update(
            key=args.key, revision=revision, current_revision=latest[args.key]["revision"]
        )
        if result == "claimed" and latest[args.key]["revision"] != revision:
            receipt["result"] = "superseded"
        receipt["ready"] = [k for k, v in board(latest).items() if v["ready"]]
    return receipt


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(run(arguments()), ensure_ascii=False))
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        sys.exit(1)
