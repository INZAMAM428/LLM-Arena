import json
import threading
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import app
from arena import execute, make_run, summary
from backends import Backend, inventory
from suite import SUITE_HASH, TASKS, grade

CATALOG = {"one": {"name": "one"}, "two": {"name": "two"}}


class Fixture:
    def __init__(self, key, info):
        self.info = info

    def start(self):
        pass

    def close(self):
        self.info["closed"] = True

    def generate(self, prompt, seed):
        if "median" in prompt:
            raise TimeoutError("busy")
        return {"answer": "43", "latency_ms": 10, "tokens": 2, "decode_s": 0.2}


class Tests(unittest.TestCase):
    def test_grading(self):
        self.assertTrue(grade(" +043.00 ", "43"))
        self.assertTrue(grade("Unknown.", "UNKNOWN"))
        for text in ("about 43", "43 km", "43.01", "43 or 44", ""):
            self.assertFalse(grade(text, "43"))

    def test_json(self):
        self.assertTrue(grade('{"b":2,"a":1}', {"a": 1, "b": 2}))
        for text in ('{"x":1,"x":0}', '{"x":false}', '{"x":NaN}', '```{"x":0}```'):
            self.assertFalse(grade(text, {"x": 0}))

    def test_metrics(self):
        rows = [
            {
                "correct": i == 1,
                "latency_ms": i,
                "category": "Python",
                "tokens": i,
                "decode_s": 1,
            }
            for i in range(1, 21)
        ]
        s = summary(
            rows + [{"correct": False, "error": "timeout", "category": "Python"}]
        )
        self.assertEqual((s["p50_ms"], s["p95_ms"], s["tokens_s"]), (10.5, 19, 10.5))
        self.assertEqual(s["accuracy"], 1 / 21)
        self.assertIsNone(summary([])["accuracy"])

    def test_repetitions_and_errors(self):
        run = make_run(list(CATALOG), CATALOG, ["Arithmetic"], 2)
        execute(run, factory=Fixture)
        a, b = run["models"]
        self.assertEqual(a["rows"], b["rows"])
        self.assertEqual(run["done"], 24)
        self.assertEqual(a["summary"]["errors"], 2)
        self.assertEqual(a["summary"]["correct"], 2)
        self.assertTrue(a["info"]["closed"])

    def test_stop(self):
        stop = threading.Event()
        run = make_run(list(CATALOG), CATALOG, ["Reasoning"])
        execute(run, lambda r: stop.set() if r["done"] == 1 else None, stop, Fixture)
        self.assertEqual((run["state"], run["done"]), ("cancelled", 1))
        self.assertTrue(run["models"][0]["info"]["closed"])

    def test_failure(self):
        run = make_run(["one"], CATALOG, ["Python"])
        with patch.object(Fixture, "start", side_effect=RuntimeError("failed")):
            execute(run, factory=Fixture)
        self.assertEqual(run["state"], "incomplete")
        self.assertIsNone(run["models"][0]["summary"]["accuracy"])

    def test_reference_verification(self):
        run = json.loads(app.REFERENCE.read_text("utf8"))
        self.assertEqual(run["tasks"], TASKS)
        self.assertEqual(run["suite_sha256"], SUITE_HASH)
        tasks = {t["id"]: t for t in TASKS}
        self.assertEqual(len(tasks), 30)
        manifest = json.loads((app.BASE / "examples/models.json").read_text())
        self.assertEqual(
            {m["sha256"] for m in manifest},
            {m["info"]["digest"] for m in run["models"]},
        )
        for model in run["models"]:
            rows = model["rows"]
            self.assertEqual(sorted(r["id"] for r in rows), sorted(tasks))
            for r in rows:
                self.assertFalse(r["error"])
                self.assertEqual(
                    grade(r["answer"], tasks[r["id"]]["expected"]), r["correct"]
                )
            self.assertEqual(summary(rows), model["summary"])
        self.assertEqual(run["done"], 90)

    def test_ollama(self):
        def handler(request):
            path = request.url.path
            if path == "/api/chat":
                data = json.loads(request.content)
                self.assertEqual(data["options"]["seed"], 22)
                self.assertFalse(data["stream"])
                return httpx.Response(
                    200,
                    json={
                        "message": {"content": "43"},
                        "eval_count": 2,
                        "eval_duration": 500000000,
                    },
                )
            return httpx.Response(
                200,
                json={
                    "/api/tags": {
                        "models": [
                            {"name": "local", "digest": "digest"},
                            {"name": "x:cloud"},
                            {"name": "alias", "remote_host": "external"},
                        ]
                    },
                    "/api/version": {"version": "fixture"},
                    "/api/ps": {"models": [{"name": "local", "size": 100}]},
                }[path],
            )

        def client(url, *args):
            return httpx.Client(base_url=url, transport=httpx.MockTransport(handler))

        with patch("backends.client", client), patch("backends.SERVER", None):
            catalog = inventory()
            self.assertEqual(list(catalog), ["ollama:local"])
            b = Backend("ollama:local", catalog["ollama:local"])
            b.start()
            self.assertEqual(b.generate("test", 22)["decode_s"], 0.5)
            b.close()
            self.assertEqual(b.info["loaded_bytes"], 100)

    def test_llama(self):
        b = Backend("gguf:test", {"name": "test"})
        b.proc = True
        data = {
            "choices": [{"message": {"content": "yes"}}],
            "usage": {"completion_tokens": 3},
            "timings": {"predicted_ms": 300},
        }
        with httpx.Client(
            base_url="http://localhost",
            transport=httpx.MockTransport(lambda r: httpx.Response(200, json=data)),
        ) as c:
            b.c = c
            row = b.generate("test", 42)
            self.assertEqual(row["decode_s"], 0.3)
            self.assertEqual(row["tokens"], 3)

    def test_api(self):
        body = {"models": ["one"], "categories": ["Python"]}
        headers = {"x-arena": "1"}
        with (
            TestClient(app.app) as client,
            patch("app.inventory", return_value=CATALOG),
        ):
            self.assertEqual(client.get("/api/runs/reference").json()["done"], 90)
            self.assertEqual(client.get("/api/runs/README.md").status_code, 404)
            self.assertEqual(client.post("/api/runs", json=body).status_code, 403)
            self.assertEqual(
                client.post(
                    "/api/runs",
                    json=body,
                    headers={**headers, "origin": "https://external.invalid"},
                ).status_code,
                403,
            )
            for changes in [
                {"models": ["../file"]},
                {"models": ["one", "one"]},
                {"categories": []},
                {"repeats": 10},
                {"seed": -1},
            ]:
                self.assertEqual(
                    client.post(
                        "/api/runs", json={**body, **changes}, headers=headers
                    ).status_code,
                    422,
                )
            with patch("app.current", {"state": "running"}):
                self.assertEqual(
                    client.post("/api/runs", json=body, headers=headers).status_code,
                    409,
                )
