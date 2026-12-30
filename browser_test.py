"""Run against an isolated temporary history. Set ARENA_TEST_MODEL for real inference."""

import csv
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright


def check(p, tmp):
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.set_default_timeout(15000)
    p.goto("http://127.0.0.1:8004")
    p.wait_for_selector("#board tr")
    assert p.locator("#board tr").count() == 3
    assert "30.0%" in p.locator("#board tr").first.inner_text()
    p.screenshot(path="docs/dashboard.png")
    p.select_option("#sort", "tokens_s")
    assert "135M" in p.locator("#board tr").first.inner_text()
    p.locator("#matrix button").first.click()
    assert p.locator("#answers article").count() == 6
    p.select_option("#outcome", "Incorrect")
    assert p.locator("#answers article").count() == 6
    p.click("#reset")
    p.click("#more")
    assert p.locator("#answers article").count() == 20
    for ext in ["json", "csv"]:
        with p.expect_download() as d:
            p.click("#" + ext)
        with d.value.path().open(encoding="utf-8", newline="") as f:
            if ext == "json":
                assert json.load(f) == json.loads(
                    Path("examples/cpu-run.json").read_text("utf-8")
                )
            else:
                assert len(list(csv.DictReader(f))) == 90
    p.set_viewport_size({"width": 390, "height": 844})
    assert p.evaluate("document.body.scrollWidth") <= 390
    p.click("#new")
    p.wait_for_selector("#groups input")
    if key := os.getenv("ARENA_TEST_MODEL"):
        p.locator(f'input[value="{key}"]').check()
        for box in p.locator("#groups input").all()[1:]:
            box.uncheck()
        p.click("#start")
        p.locator("#meta").filter(has_text="6 / 6").filter(
            has_text="completed"
        ).wait_for(timeout=120000)
        assert "6 / 6" in p.inner_text("#meta")
        assert p.locator("#answers .error").count() == 0
        p.reload()
        p.wait_for_selector("#board tr")
        assert "6 / 6" in p.inner_text("#meta")
        p.click("#new")
        p.wait_for_selector("#groups input")
        p.locator(f'input[value="{key}"]').check()
        p.click("#start")
        p.wait_for_selector("#stop")
        p.click("#stop")
        p.locator("#meta").filter(has_text="cancelled").wait_for(timeout=120000)
        p.select_option("#history", "reference")
        p.wait_for_selector("#board tr:nth-child(3)")
    else:
        p.click("#close")
    assert not errors, errors
    print("Browser checks passed")


if __name__ == "__main__":
    history = tempfile.TemporaryDirectory()
    os.environ["ARENA_RUNS"] = history.name
    proc = subprocess.Popen([sys.executable, "app.py"])
    try:
        for i in range(100):
            if proc.poll() is not None:
                raise RuntimeError("Server failed to start")
            try:
                if httpx.get("http://127.0.0.1:8004/", trust_env=False).is_success:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        with sync_playwright() as pw, tempfile.TemporaryDirectory() as tmp:
            browser = pw.chromium.launch(
                executable_path=os.getenv("CHROME_BIN"), args=["--disable-gpu"]
            )
            try:
                check(
                    browser.new_page(viewport={"width": 1380, "height": 980}), Path(tmp)
                )
            finally:
                browser.close()
    finally:
        proc.terminate()
        proc.wait()
        history.cleanup()
