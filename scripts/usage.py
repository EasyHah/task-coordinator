"""Offline daily counters for the coordinator. Does not invoke a model or send messages."""

import argparse
import json
import os
import sqlite3
import sys
import tempfile
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ZONE = timezone(timedelta(hours=8))
KINDS = {"交付", "里程碑", "卡点", "解除", "失败", "审阅"}


def stamp(value):
    d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not d.tzinfo:
        raise ValueError("timestamp has no timezone")
    return d


def aggregate(mem, begin, end):
    ids = set()
    kinds = Counter()
    stats = {
        "events": 0,
        "wake_requests": 0,
        "flagged": 0,
        "harness_jobs": 0,
        "harness_sessions": 0,
        "harness_tokens": 0,
        "local_jobs": 0,
    }
    path = mem / "relay.sqlite3"
    if path.exists():
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=15)) as db:
            db.execute("BEGIN")
            tables = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
            if "routes" in tables:
                ids = {
                    v
                    for row in db.execute("SELECT coordinator,worker FROM routes")
                    for v in row
                    if v
                }
            if "events" in tables:
                bounds = (begin.isoformat(), end.isoformat())
                for kind, n in db.execute(
                    "SELECT kind,count(*) FROM events WHERE created>=? AND created<? GROUP BY kind",
                    bounds,
                ):
                    kinds[kind if kind in KINDS else "其他"] += n
                    stats["events"] += n
                for table, field in (("wakes", "wake_requests"), ("attention", "flagged")):
                    if table in tables:
                        stats[field] = db.execute(
                            f"SELECT count(*) FROM events JOIN {table} USING(ticket,seq) WHERE created>=? AND created<?",
                            bounds,
                        ).fetchone()[0]
                    elif stats["events"]:
                        stats[field] = None
    for path in (mem.parent / "bridge" / "jobs").glob("*/state.json"):
        try:
            job = json.loads(path.read_text(encoding="utf-8-sig"))
            if not begin <= stamp(job["created"]) < end:
                continue
            if job["mode"] in ("inventory", "audit"):
                stats["local_jobs"] += 1
            else:
                sessions = len(job["sessions"])
                tokens = int(job["tokens"])
                stats["harness_jobs"] += 1
                stats["harness_sessions"] += sessions
                stats["harness_tokens"] += tokens
        except (ValueError, OSError, TypeError, KeyError, AttributeError):
            stats["incomplete_jobs"] = stats.get("incomplete_jobs", 0) + 1
    return dict(stats, kinds=dict(kinds)), ids


def estimate(base, ids, begin, end):
    counts = Counter(samples=0, cached_input=0, uncached_input=0, output=0)
    if not ids or not base.is_dir():
        return {"available": False, **counts}
    matched = 0
    for path in base.glob("*/*/*/rollout-*.jsonl"):
        try:
            if path.stat().st_mtime < begin.timestamp():
                continue
            with path.open("rb") as stream:
                meta = json.loads(next(stream))["payload"]
                src = meta.get("source")
                sub = src.get("subagent") if isinstance(src, dict) else None
                spawn = sub.get("thread_spawn") if isinstance(sub, dict) else None
                parent = spawn.get("parent_thread_id") if isinstance(spawn, dict) else None
                if meta.get("id") not in ids and parent not in ids:
                    continue
                matched += 1
                prev = None
                for line in stream:
                    if b'"token_count"' not in line:
                        continue
                    try:
                        e = json.loads(line)
                        payload = e["payload"]
                        if (
                            e.get("type") != "event_msg"
                            or payload.get("type") != "token_count"
                            or not payload.get("info")
                        ):
                            continue
                        ts = stamp(e["timestamp"])
                        if ts >= end:
                            break
                        info = payload["info"]
                        cur = Counter(info["total_token_usage"])
                        if ts >= begin and cur != prev:
                            if prev is not None and all(
                                cur[k] >= prev[k]
                                for k in ("input_tokens", "cached_input_tokens", "output_tokens")
                            ):
                                delta = cur - prev
                            else:
                                delta = Counter(info.get("last_token_usage") or {})
                                if not delta:
                                    counts["incomplete_samples"] += 1
                            if delta:
                                counts.update(
                                    samples=1,
                                    cached_input=delta["cached_input_tokens"],
                                    uncached_input=max(
                                        0, delta["input_tokens"] - delta["cached_input_tokens"]
                                    ),
                                    output=delta["output_tokens"],
                                )
                        prev = cur
                    except (KeyError, ValueError, TypeError, AttributeError):
                        counts["incomplete_samples"] += 1
        except (ValueError, KeyError, TypeError, OSError, StopIteration, AttributeError):
            counts["incomplete_files"] += 1
    return {"available": bool(counts["samples"]), "matched_files": matched, **counts}


def snapshot(mem, day, with_tokens, now):
    begin = datetime.combine(day, datetime.min.time(), tzinfo=ZONE).astimezone(timezone.utc)
    end = begin + timedelta(days=1)
    stats, ids = aggregate(mem, begin, end)
    report = {
        "day": day.isoformat(),
        "start": "00:00",
        "end": None,
        "as_of": now.isoformat(),
        "partial": now < end,
        "prefix": "",
        "relay_and_bridge": stats,
    }
    if with_tokens:
        sessions = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "sessions"
        report["codex_thread_estimate"] = estimate(sessions, ids, begin, end)
    return report


def save(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as f:
        tmp = Path(f.name)
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def ensure(mem, now):
    today = now.astimezone(ZONE).date()
    updated = []
    for day in (today - timedelta(days=1), today):
        path = mem.parent / "usage" / (day.isoformat() + ".json")
        if path.exists():
            try:
                r = json.loads(path.read_text(encoding="utf-8-sig"))
                if (
                    r.get("day") == day.isoformat()
                    and "codex_thread_estimate" in r
                    and (day == today or r.get("partial", True) is False)
                ):
                    continue
            except (ValueError, AttributeError):
                pass
        save(path, snapshot(mem, day, True, now))
        updated.append(day.isoformat())
    return {"updated": updated}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--day", type=date.fromisoformat)
    ap.add_argument(
        "--tokens", action="store_true", help="Include local Codex session token counters"
    )
    ap.add_argument("--save", action="store_true")
    ap.add_argument(
        "--ensure", action="store_true", help="Finalize yesterday and save today's first snapshot"
    )
    a = ap.parse_args()
    now = datetime.now(ZONE)
    mem = Path(
        os.environ.get("TASK_COORDINATOR_MEMORY_DIR", Path.home() / ".task-coordinator" / "memory")
    )
    if not mem.is_absolute():
        raise ValueError("absolute memory directory required")
    if a.ensure:
        if a.day or a.save or not a.tokens:
            ap.error("--ensure requires --tokens and excludes --day and --save")
        return ensure(mem, now)
    day = a.day or now.date()
    if day > now.date():
        ap.error("future day")
    report = snapshot(mem, day, a.tokens, now)
    if a.save:
        if not a.tokens:
            ap.error("--save requires --tokens")
        save(mem.parent / "usage" / (day.isoformat() + ".json"), report)
    return report


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps({"ok": True, **main()}, ensure_ascii=False))
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        sys.exit(1)
