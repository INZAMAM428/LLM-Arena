import argparse
import datetime as dt
import json
import math
import platform
import random
import statistics
import threading
import time
import uuid
from pathlib import Path

import psutil

from backends import Backend, inventory, rate
from suite import CASES, SUITE_HASH, SYSTEM, TASKS, grade


def now():
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def summary(rows):
    n = len(rows)
    ok = sum(r["correct"] for r in rows)
    elapsed = sorted(r["latency_ms"] for r in rows if not r.get("error"))
    timed = [r for r in rows if r.get("tokens") and r.get("decode_s")]
    by = {}
    for category in CASES:
        part = [r for r in rows if r["category"] == category]
        if part:
            by[category] = {
                "correct": sum(r["correct"] for r in part),
                "count": len(part),
            }
    return {
        "count": n,
        "correct": ok,
        "accuracy": ok / n if n else None,
        "errors": sum(bool(r.get("error")) for r in rows),
        "p50_ms": statistics.median(elapsed) if elapsed else None,
        "p95_ms": elapsed[math.ceil(0.95 * len(elapsed)) - 1] if elapsed else None,
        "tokens_s": rate(
            sum(r["tokens"] for r in timed), sum(r["decode_s"] for r in timed)
        ),
        "categories": by,
    }


def make_run(keys, catalog, categories, repeats=1, seed=42):
    if (
        not 1 <= len(keys) <= 6
        or len(set(keys)) != len(keys)
        or any(k not in catalog for k in keys)
    ):
        raise ValueError("Select one to six different installed models.")
    if (
        not 1 <= repeats <= 5
        or not categories
        or any(c not in CASES for c in categories)
    ):
        raise ValueError("Choose task groups and one to five repeats.")
    tasks = [x for x in TASKS if x["category"] in categories]
    return {
        "id": uuid.uuid4().hex,
        "started": now(),
        "state": "queued",
        "suite_sha256": SUITE_HASH,
        "system": SYSTEM,
        "platform": {
            "os": platform.system(),
            "arch": platform.machine(),
            "cpu_threads": psutil.cpu_count(),
            "ram_bytes": psutil.virtual_memory().total,
        },
        "settings": {
            "seed": seed,
            "repeats": repeats,
            "context": 2048,
            "max_tokens": 48,
            "temperature": 0,
            "categories": list(dict.fromkeys(categories)),
        },
        "total": len(tasks) * len(keys) * repeats,
        "done": 0,
        "tasks": tasks,
        "models": [
            {
                "key": k,
                "info": catalog[k].copy(),
                "status": "waiting",
                "rows": [],
                "summary": summary([]),
            }
            for k in keys
        ],
    }


def execute(run, notify=lambda state: None, cancel=None, factory=Backend):
    cancel = cancel or threading.Event()
    seed = run["settings"]["seed"]
    run["state"] = "running"
    for model in run["models"]:
        if cancel.is_set():
            break
        key = model["key"]
        model["status"] = "loading"
        notify(run)
        backend = factory(key, model["info"])
        try:
            start = time.perf_counter()
            backend.start()
            model["setup_ms"] = round((time.perf_counter() - start) * 1000, 2)
            model["status"] = "warming"
            notify(run)
            warm = backend.generate("Reply with the single word READY.", seed)
            model["warmup_ms"] = warm["latency_ms"]
            model["status"] = "running"
            notify(run)
            for rep in range(run["settings"]["repeats"]):
                tasks = run["tasks"].copy()
                random.Random(seed + rep).shuffle(tasks)
                for task in tasks:
                    if cancel.is_set():
                        break
                    row = {
                        "id": task["id"],
                        "category": task["category"],
                        "repeat": rep + 1,
                    }
                    try:
                        result = backend.generate(task["prompt"], seed + rep)
                        row.update(
                            result,
                            correct=grade(result["answer"], task["expected"]),
                            error=None,
                        )
                    except Exception as exc:  # noqa: BLE001 - preserve partial results on adapter failure
                        row.update(
                            correct=False,
                            answer="",
                            error=f"{type(exc).__name__}: {str(exc)[:200]}",
                        )
                    model["rows"].append(row)
                    model["summary"] = summary(model["rows"])
                    run["done"] += 1
                    notify(run)
                if cancel.is_set():
                    break
            model["status"] = "cancelled" if cancel.is_set() else "complete"
        except Exception as exc:  # noqa: BLE001 - preserve partial results on adapter failure
            model.update(
                status="failed", error=f"{type(exc).__name__}: {str(exc)[:200]}"
            )
        finally:
            try:
                backend.close()
            except Exception as exc:  # noqa: BLE001 - preserve partial results on adapter failure
                model.update(status="failed", error=f"Cleanup failed: {str(exc)[:180]}")
            model["info"] = backend.info
            notify(run)
    run["state"] = (
        "cancelled"
        if cancel.is_set()
        else "incomplete"
        if run["done"] != run["total"]
        or any(m["status"] == "failed" for m in run["models"])
        else "completed"
    )
    run["finished"] = now()
    notify(run)
    return run


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    catalog = inventory()
    if not args.models:
        print(json.dumps(catalog, indent=2))
        raise SystemExit
    keys = list(catalog) if args.models == ["all"] else args.models
    run = make_run(keys, catalog, list(CASES), args.repeats)
    if args.out is None:
        args.out = Path("runs") / (run["id"] + ".json")
    args.out.parent.mkdir(parents=True, exist_ok=True)

    def progress(state):
        if state["done"] % 6 == 0:
            print(
                state["done"],
                state["state"],
                [m["status"] for m in state["models"]],
                flush=True,
            )

    execute(run, progress)
    args.out.write_text(json.dumps(run, indent=2), encoding="utf-8")
    for m in run["models"]:
        print(m["key"], m.get("error", m["summary"]))
    if run["state"] != "completed":
        raise SystemExit(1)
