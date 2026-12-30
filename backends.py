"""Loopback-only inference adapters. Clients can select only inventoried models."""

import hashlib
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx
import psutil

from suite import SYSTEM

BASE = Path(__file__).resolve().parent
OLLAMA = "http://127.0.0.1:11434"
GGUF = Path(os.getenv("ARENA_MODELS", BASE / "models"))
SERVER = os.getenv("ARENA_SERVER") or shutil.which("llama-server")
THREADS = max(1, min(16, int(os.getenv("ARENA_THREADS", "4"))))


def client(url, timeout=90):
    return httpx.Client(base_url=url, timeout=timeout, trust_env=False)


def inventory():
    catalog = {}
    if SERVER and Path(SERVER).is_file():
        for path in sorted(GGUF.glob("*.gguf")):
            if path.is_file() and not path.is_symlink():
                catalog["gguf:" + path.name] = {
                    "name": path.name[:-5],
                    "backend": "llama.cpp",
                    "bytes": path.stat().st_size,
                }
    try:
        with client(OLLAMA, 2) as c:
            items = c.get("/api/tags").raise_for_status().json()["models"]
            for item in items:
                name = item["name"]
                if (
                    item.get("remote_host")
                    or item.get("remote_model")
                    or name.endswith(("-cloud", ":cloud"))
                ):
                    continue
                catalog["ollama:" + name] = {
                    "name": name,
                    "backend": "Ollama",
                    "bytes": item.get("size"),
                    "digest": item.get("digest"),
                }
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        pass
    return catalog


def rate(count, seconds):
    return count / seconds if count and seconds and seconds > 0 else None


class Backend:
    def __init__(self, key, info):
        self.key = key
        self.info = info.copy()
        self.name = info["name"]
        self.proc = None
        self.c = None
        self.peak = None
        self.stop = threading.Event()
        self.monitor = None

    def observe(self):
        proc = psutil.Process(self.proc.pid)
        while not self.stop.wait(0.1):
            try:
                self.peak = max(self.peak or 0, proc.memory_info().rss)
            except psutil.Error:
                return

    def start(self):
        if self.key.startswith("ollama:"):
            self.c = client(OLLAMA)
            self.info["runtime_version"] = (
                self.c.get("/api/version").raise_for_status().json()["version"]
            )
            return
        path = GGUF / self.key.split(":", 1)[1]
        with path.open("rb") as f:
            self.info["digest"] = hashlib.file_digest(f, "sha256").hexdigest()
        version = subprocess.run(
            [SERVER, "--version"],
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.info.update(
            runtime_version=(version.stdout + version.stderr).strip().splitlines()[0],
            threads=THREADS,
        )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        cmd = [
            SERVER,
            "-m",
            str(path.resolve()),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "-c",
            "2048",
            "-np",
            "1",
            "-t",
            str(THREADS),
            "-ngl",
            "0",
            "--no-webui",
        ]
        self.proc = subprocess.Popen(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        self.monitor = threading.Thread(target=self.observe, daemon=True)
        self.monitor.start()
        self.c = client(f"http://127.0.0.1:{port}")
        for _ in range(600):
            if self.proc.poll() is not None:
                raise RuntimeError(
                    "llama-server stopped during startup. Check GGUF compatibility and available RAM."
                )
            try:
                if self.c.get("/health", timeout=1).is_success:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        raise RuntimeError("Server startup timed out")

    def generate(self, prompt, seed):
        messages = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": prompt},
        ]
        t = time.perf_counter()
        if self.proc:
            data = (
                self.c.post(
                    "/v1/chat/completions",
                    json={
                        "messages": messages,
                        "model": self.name,
                        "max_tokens": 48,
                        "temperature": 0,
                        "seed": seed,
                        "stream": False,
                        "cache_prompt": False,
                    },
                )
                .raise_for_status()
                .json()
            )
            choice = data["choices"][0]
            answer = choice["message"]["content"]
            tokens = data.get("usage", {}).get("completion_tokens")
            duration = data.get("timings", {}).get("predicted_ms", 0) / 1000
            reason = choice.get("finish_reason")
        else:
            data = (
                self.c.post(
                    "/api/chat",
                    json={
                        "model": self.name,
                        "messages": messages,
                        "stream": False,
                        "options": {
                            "temperature": 0,
                            "seed": seed,
                            "num_ctx": 2048,
                            "num_predict": 48,
                        },
                    },
                )
                .raise_for_status()
                .json()
            )
            answer = data["message"]["content"]
            tokens = data.get("eval_count")
            duration = data.get("eval_duration", 0) / 1e9
            reason = data.get("done_reason")
        if not isinstance(answer, str):
            raise TypeError("Non-text response")
        return {
            "answer": answer,
            "latency_ms": round((time.perf_counter() - t) * 1000, 3),
            "tokens": tokens,
            "decode_s": duration or None,
            "finish": reason,
        }

    def close(self):
        self.stop.set()
        if self.monitor:
            self.monitor.join(timeout=1)
        if self.proc:
            self.info["peak_rss_bytes"] = self.peak
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        elif self.c:
            try:
                items = self.c.get("/api/ps", timeout=2).json()["models"]
                for m in items:
                    if self.name == m.get("name"):
                        self.info.update(
                            loaded_bytes=m.get("size"), vram_bytes=m.get("size_vram")
                        )
            except (httpx.HTTPError, ValueError, KeyError):
                pass
        if self.c:
            self.c.close()
